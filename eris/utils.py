"""
eris_fixes.py - drop-in fixes for the blockers found in the first ERIS LibriSpeech run.

  1. moonshine_words()        clean transcript + REAL word timestamps via the Python API (no CLI, no log parsing)
  2. align_words()            similarity-weighted word alignment (fixes flour/fattened/sauce mis-pairing)
  3. canon_phones()           one phone representation for POWSM *and* eSpeak (no UNKNOWN tokens)
  4. ctc_force_align()        numpy CTC Viterbi (torchaudio.functional.forced_align was removed in torchaudio 2.9)
  5. confusion_table()        expected->observed counts: run on CLEAN adult speech to find representation mismatches
  6. slice_phones_per_word()  phones assigned to words by audio slice, never by position in a long phone string

Parts 2, 3, 4, 5 are tested offline (tests/test_fixes.py). Parts 1 and 6 and Wav2Vec2CtcAligner need the real
models and have NOT been run by the author - run them on Kaggle and check the printed diagnostics.
"""
import os, re, subprocess, unicodedata
from difflib import SequenceMatcher
import numpy as np

# ----------------------------------------------------------------------------- text
def norm_words(text):
    """Lowercase, split hyphen compounds ('flower-fat' -> 'flower','fat'), keep apostrophes."""
    text = unicodedata.normalize("NFKC", str(text or "")).lower().replace("’", "'")
    text = re.sub(r"[-‐-―]", " ", text)
    text = re.sub(r"[^a-z0-9'\s]", " ", text)
    return [w.strip("'") for w in text.split() if w.strip("'")]


# ----------------------------------------------------------------------------- 2. word alignment
def _sub_cost(a, b):
    if a == b:
        return 0.0
    r = SequenceMatcher(None, a, b).ratio()          # 0..1 letter similarity
    return 0.45 + 0.55 * (1.0 - r)                    # similar words ~0.5, unrelated ~1.0 (< del+ins = 2.0)


def align_words(ref, hyp):
    """Return [(ref_index|None, hyp_index|None, op)] with op in match/sub/del/ins."""
    n, m = len(ref), len(hyp)
    D = np.zeros((n + 1, m + 1)); B = np.zeros((n + 1, m + 1), dtype=int)  # 0 diag,1 del,2 ins
    D[:, 0] = np.arange(n + 1); B[1:, 0] = 1
    D[0, :] = np.arange(m + 1); B[0, 1:] = 2
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            c = (D[i-1, j-1] + _sub_cost(ref[i-1], hyp[j-1]), D[i-1, j] + 1.0, D[i, j-1] + 1.0)
            B[i, j] = int(np.argmin(c)); D[i, j] = c[B[i, j]]
    out, i, j = [], n, m
    while i or j:
        b = B[i, j]
        if i and j and b == 0:
            out.append((i-1, j-1, "match" if ref[i-1] == hyp[j-1] else "sub")); i -= 1; j -= 1
        elif i and (b == 1 or not j):
            out.append((i-1, None, "del")); i -= 1
        else:
            out.append((None, j-1, "ins")); j -= 1
    return out[::-1]


# ----------------------------------------------------------------------------- 3. phone canonicalisation
_STRIP = set("ːˑˈˌ.‿͜͡ʰʲʷˠˤ˞")  # ː ˑ ˈ ˌ . ‿ tie bars ʰ ʲ ʷ ˠ ˤ ˞
_MAP = {"ɡ": "g", "ɹ": "r", "ɻ": "r", "ɾ": "t", "ɫ": "l", "ʧ": "tʃ", "ʤ": "dʒ", "ɚ": "ər", "ɝ": "ɜr",
        "ᵻ": "ɪ", "ᵿ": "ʊ", "ɐ": "ə"}


def canon_phones(tokens):
    """Tokens (any IPA chunking) -> flat list of single-character phones.
    Both sides pass through this, so 'aʊ' vs 'a','ʊ' or 'tʰ' vs 't' can never cause a mismatch."""
    out = []
    for tok in tokens:
        if tok.startswith("<") and tok.endswith(">"):
            continue
        s = []
        for ch in unicodedata.normalize("NFD", tok):
            if ch in _STRIP or unicodedata.category(ch).startswith("M"):
                continue
            s.append(_MAP.get(ch, ch))
        out += [c for c in "".join(s) if unicodedata.category(c).startswith("L")]
    return out


def parse_powsm(raw):
    """'<notimestamps> /pʰ//ɔ//s/' -> ['pʰ','ɔ','s']; falls back to whitespace tokens."""
    raw = raw.split("<notimestamps>")[-1]
    toks = re.findall(r"/([^/]+)/", raw)
    return toks if toks else [t for t in raw.split() if not (t.startswith("<") and t.endswith(">"))]


def espeak_word_phones(word, voice="en-us"):
    """eSpeak-NG phones for ONE word (never a whole sentence), canonicalised."""
    p = subprocess.run(
        ["espeak-ng", "-q", "--ipa", "-v", voice, word],
        capture_output=True, encoding="utf-8", errors="replace", timeout=30,
    )
    ipa = (p.stdout or "").replace("‍", "").replace("_", "").strip()
    return canon_phones([ipa])


# ----------------------------------------------------------------------------- 5. confusion table
def phone_ops(ref, hyp):
    """Plain Levenshtein on phone lists -> list of (op, ref_phone, hyp_phone)."""
    n, m = len(ref), len(hyp)
    D = np.zeros((n + 1, m + 1), dtype=int); D[:, 0] = np.arange(n + 1); D[0, :] = np.arange(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = min(D[i-1, j-1] + (ref[i-1] != hyp[j-1]), D[i-1, j] + 1, D[i, j-1] + 1)
    ops, i, j = [], n, m
    while i or j:
        if i and j and D[i, j] == D[i-1, j-1] + (ref[i-1] != hyp[j-1]):
            ops.append(("C" if ref[i-1] == hyp[j-1] else "S", ref[i-1], hyp[j-1])); i -= 1; j -= 1
        elif i and D[i, j] == D[i-1, j] + 1:
            ops.append(("D", ref[i-1], "")); i -= 1
        else:
            ops.append(("I", "", hyp[j-1])); j -= 1
    return ops[::-1]


def confusion_table(pairs):
    """pairs = [(expected_phones, observed_phones), ...] from CORRECTLY READ speech.
    Returns Counter-like dict {(expected, observed): count}, sorted. Frequent pairs = systematic model/G2P
    mismatch (add them as near-equivalents), NOT child errors."""
    from collections import Counter
    c = Counter()
    for e, o in pairs:
        for op, r, h in phone_ops(e, o):
            if op != "C":
                c[(r or "-", h or "-")] += 1
    return dict(c.most_common())


# ----------------------------------------------------------------------------- 4. CTC forced alignment
def ctc_force_align(log_probs, targets, blank=0):
    """Viterbi forced alignment. log_probs: (T,V) log-softmax. targets: token ids (no blanks).
    Returns per-token (start_frame, end_frame_exclusive, mean_logprob)."""
    lp = np.asarray(log_probs, dtype=np.float64)
    T = lp.shape[0]; L = len(targets); S = 2 * L + 1
    if L == 0 or T < L:
        raise ValueError(f"cannot align {L} tokens to {T} frames")
    ext = np.full(S, blank); ext[1::2] = targets
    NEG = -1e30
    dp = np.full((T, S), NEG); bp = np.zeros((T, S), dtype=np.int64)
    dp[0, 0] = lp[0, blank]; dp[0, 1] = lp[0, ext[1]]
    can_skip = np.zeros(S, dtype=bool)
    can_skip[2:] = (ext[2:] != blank) & (ext[2:] != ext[:-2])
    idx = np.arange(S)
    for t in range(1, T):
        prev = dp[t-1]
        c0 = prev
        c1 = np.concatenate(([NEG], prev[:-1]))
        c2 = np.concatenate(([NEG, NEG], prev[:-2])); c2 = np.where(can_skip, c2, NEG)
        stack = np.vstack([c0, c1, c2]); k = stack.argmax(0)
        dp[t] = stack[k, idx] + lp[t, ext]; bp[t] = idx - k
    s = S - 1 if dp[T-1, S-1] >= dp[T-1, S-2] else S - 2
    states = np.zeros(T, dtype=np.int64)
    for t in range(T - 1, -1, -1):
        states[t] = s; s = bp[t, s]
    spans = []
    for i in range(L):
        fr = np.flatnonzero(states == 2 * i + 1)
        if len(fr) == 0:
            spans.append((None, None, None)); continue
        spans.append((int(fr[0]), int(fr[-1]) + 1, float(lp[fr, targets[i]].mean())))
    return spans


def words_from_token_spans(token_spans, token_word_index, n_words, frame_s):
    """Merge token spans into words -> [{start,end,score}|None]. score = mean token log-prob (low = suspicious)."""
    words = [None] * n_words
    for w in range(n_words):
        sp = [s for s, wi in zip(token_spans, token_word_index) if wi == w and s[0] is not None]
        if sp:
            words[w] = {"start": sp[0][0] * frame_s, "end": sp[-1][1] * frame_s, "score": float(np.mean([s[2] for s in sp]))}
    return words


class Wav2Vec2CtcAligner:
    """Align a word list to audio with facebook/wav2vec2-base-960h (letters). NOT run by the author.
    Align the words the child was RECOGNISED as saying (not the reference), and treat low `score` words as
    unreliable - an aligner will happily place a word that was never spoken."""
    def __init__(self, model_id="facebook/wav2vec2-base-960h", device=None):
        import torch
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        self.torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.proc = Wav2Vec2Processor.from_pretrained(model_id)
        self.model = Wav2Vec2ForCTC.from_pretrained(model_id).to(self.device).eval()
        self.vocab = self.proc.tokenizer.get_vocab()

    def align(self, audio_16k, words):
        torch = self.torch
        x = self.proc(audio_16k, sampling_rate=16000, return_tensors="pt").input_values.to(self.device)
        with torch.inference_mode():
            lp = torch.log_softmax(self.model(x).logits, -1)[0].cpu().numpy()
        blank = self.vocab.get("<pad>", 0); delim = self.vocab["|"]
        ids, widx, keep = [], [], []
        for w, word in enumerate(words):
            chars = [self.vocab[c] for c in re.sub(r"[^A-Z']", "", word.upper()) if c in self.vocab]
            if not chars:
                continue
            if ids:
                ids.append(delim); widx.append(-1)
            ids += chars; widx += [w] * len(chars)
        spans = ctc_force_align(lp, ids, blank)
        return words_from_token_spans(spans, widx, len(words), len(audio_16k) / 16000 / lp.shape[0])


# ----------------------------------------------------------------------------- 1. Moonshine (Python API)
_WTS_ASSET = {"TINY": "decoder_with_attention.ort", "BASE": "decoder_with_attention.ort",
              "TINY_STREAMING": "decoder_kv_with_attention.ort", "SMALL_STREAMING": "decoder_kv_with_attention.ort",
              "MEDIUM_STREAMING": "decoder_kv_with_attention.ort"}


def moonshine_words_from_lines(lines):
    """TranscriptLine objects -> (words, basis). Handles word times relative to the line OR to the recording."""
    words, rel_votes, abs_votes = [], 0, 0
    for ln in lines:
        ws = getattr(ln, "words", None) or []
        if ws and ln.start_time > 0.05:
            if max(w.end for w in ws) <= ln.duration + 0.05: rel_votes += 1
            else: abs_votes += 1
    relative = rel_votes > abs_votes
    for ln in lines:
        ws = getattr(ln, "words", None) or []
        off = ln.start_time if relative else 0.0
        if ws:
            words += [{"text": w.word, "start": w.start + off, "end": w.end + off, "conf": w.confidence} for w in ws]
        else:
            words += [{"text": t, "start": None, "end": None, "conf": None} for t in ln.text.split()]
    basis = "relative_to_line" if relative else ("absolute" if abs_votes else "single_line_or_unknown")
    return words, basis


def moonshine_words(audio_16k, arch="BASE", chunk_s=0.5):
    """Clean final transcript + word times from the Python API. audio_16k: float32 mono numpy array.
    arch: TINY, BASE, TINY_STREAMING, SMALL_STREAMING, MEDIUM_STREAMING  (there is NO English BASE_STREAMING).
    Downloads the extra attention-decoder file that the CLI skipped, and fails loudly if it is missing."""
    from moonshine_voice import ModelArch, Transcriber, get_model_for_language
    path, arch_enum = get_model_for_language("en", getattr(ModelArch, arch), include_word_timestamps=True)
    asset = _WTS_ASSET[arch]
    if not os.path.exists(os.path.join(str(path), asset)):
        raise RuntimeError(f"word-timestamp asset {asset} not found in {path}; files: {os.listdir(path)}")
    tr = Transcriber(path, arch_enum, update_interval=chunk_s, options={"word_timestamps": True})
    stream = tr.create_stream(update_interval=chunk_s); stream.start()
    step = int(16000 * chunk_s)
    for i in range(0, len(audio_16k), step):
        stream.add_audio(audio_16k[i:i + step].tolist(), 16000)
    transcript = stream.stop()
    lines = [l for l in transcript.lines if l.text.strip()]
    words, basis = moonshine_words_from_lines(lines)
    return {"text": " ".join(l.text.strip() for l in lines), "words": words, "timestamp_basis": basis,
            "has_word_times": any(w["start"] is not None for w in words), "n_lines": len(lines)}


# ----------------------------------------------------------------------------- 6. phones per word
def slice_phones_per_word(audio_16k, words, recognize, pad_s=0.05, min_s=0.08):
    """For each word with times, run `recognize(audio_slice)->list[str]` (POWSM-CTC tokens) on that slice only.
    Phones therefore belong to a word because of WHERE THE AUDIO IS, not because of their position in a string."""
    out, dur = [], len(audio_16k) / 16000
    for w in words:
        if w["start"] is None or w["end"] is None or w["end"] - w["start"] < min_s:
            out.append({"word": w["text"], "phones": None, "reason": "no_usable_time_span"}); continue
        a = int(max(0, w["start"] - pad_s) * 16000); b = int(min(dur, w["end"] + pad_s) * 16000)
        out.append({"word": w["text"], "phones": canon_phones(recognize(audio_16k[a:b])), "span": (a / 16000, b / 16000)})
    return out
