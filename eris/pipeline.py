"""
eris_pipeline.py - fuse the WORD branch (Nemotron ASR) with the PHONE branch (Pasketti) for one
finalized reading segment, and wrap it in a small session object that enforces the
"finish chunk N before chunk N+1" deadline.

Division of labour (nothing here re-implements either model):
  word branch  -> what was said: omissions, substitutions, insertions, repetitions, pauses, WER
  phone branch -> how it was said: phonological substitutions/omissions inside words that WERE said
  fusion       -> uses the word evidence to decide which phone candidates can be trusted

Fusion rules (all in fuse()):
  word correct              phone candidates kept; reliability 'high' if ASR and Pasketti agree on
                            where the word is in time, otherwise 'low' (timing_mismatch)
  word substituted, near    ASR heard a similar-sounding word (child mispronounced it, ASR snapped to
                            the nearest word): phone candidates kept as the diagnostic, 'medium'
  word substituted, far     a different word was said: forced alignment of the expected phones to the
                            audio is meaningless -> phone candidates suppressed, word event reported
  word omitted              same: phone candidates suppressed, omission reported
Phone candidates are never silently dropped: suppressed ones are listed under 'suppressed_phone_candidates'
with the reason.

ASR backends only need .transcribe_words(audio_16k) -> {"text": str, "words": [{"word","start","end"[,"confidence"]}]}
so Nemotron can be swapped for Moonshine, a streaming loop, or precomputed JSON without touching the rest.
"""
import difflib
import os
import re
import tempfile
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

STRIP_CHARS = '.,!?\u201c\u201d"\u2019\''   # identical to run_pasketti_eris so word_index lines up

DEFAULT_CFG = {
    "near_miss_similarity": 0.6,     # difflib ratio between reference word and heard word
    "long_pause_s": 1.0,             # silence between consecutive heard words reported as a pause/hesitation
    "timing_tolerance_s": 0.5,       # max centre distance between ASR word span and Pasketti word span
    "low_asr_confidence": 0.5,       # only used if the backend supplies per-word confidence
    "parallel": True,                # run both branches concurrently
    # Whole-word guessing detection thresholds
    "guessing_length_tolerance": 2,      # max letter difference for "similar length" 
    "guessing_max_correct_ratio": 0.5,   # if >50% phones correct, NOT guessing
}


# ----------------------------------------------------------------------------- text helpers
def split_reference(reference_text):
    """Same tokenisation as run_pasketti_eris, so word_index means the same thing in both branches."""
    words = [w.strip(STRIP_CHARS) for w in reference_text.split()]
    return [w for w in words if w]


def norm_word(w):
    w = w.lower().replace("\u2019", "'")
    w = re.sub(r"[^a-z0-9']", "", w)
    return w.strip("'")


def similarity(a, b):
    return difflib.SequenceMatcher(None, a, b).ratio()


# ----------------------------------------------------------------------------- word alignment
def align_words(ref_norm, hyp_norm):
    """Levenshtein alignment. Returns ops: ('match'|'sub'|'del'|'ins', ref_idx|None, hyp_idx|None).
    del = reference word not heard (omission); ins = heard word not in reference."""
    n, m = len(ref_norm), len(hyp_norm)
    D = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        D[i][0] = float(i)
    for j in range(1, m + 1):
        D[0][j] = float(j)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            same = ref_norm[i - 1] == hyp_norm[j - 1]
            sub_cost = 0.0 if same else 1.0
            D[i][j] = min(D[i - 1][j - 1] + sub_cost, D[i - 1][j] + 1.0, D[i][j - 1] + 1.0)
    ops, i, j = [], n, m
    while i > 0 or j > 0:
        if i > 0 and j > 0:
            same = ref_norm[i - 1] == hyp_norm[j - 1]
            if D[i][j] == D[i - 1][j - 1] + (0.0 if same else 1.0):      # diagonal first (deterministic)
                ops.append(("match" if same else "sub", i - 1, j - 1))
                i, j = i - 1, j - 1
                continue
        if i > 0 and D[i][j] == D[i - 1][j] + 1.0:
            ops.append(("del", i - 1, None))
            i -= 1
        else:
            ops.append(("ins", None, j - 1))
            j -= 1
    ops.reverse()
    return ops


def word_events_from_alignment(ref_words, hyp_words, cfg):
    """hyp_words: list of dicts with word, start, end (start/end may be None), optional confidence."""
    ref_norm = [norm_word(w) for w in ref_words]
    hyp_norm = [norm_word(h["word"]) for h in hyp_words]
    ops = align_words(ref_norm, hyp_norm)

    events, extra = [], []
    for op, i, j in ops:
        if op in ("match", "sub"):
            h = hyp_words[j]
            prev_end = hyp_words[j - 1].get("end") if j > 0 else None
            pause = None
            if h.get("start") is not None and prev_end is not None:
                pause = round(max(0.0, h["start"] - prev_end), 3)
            sim = similarity(ref_norm[i], hyp_norm[j])
            events.append({
                "word_index": i, "word": ref_words[i],
                "status": "correct" if op == "match" else "substituted",
                "heard": h["word"], "start": h.get("start"), "end": h.get("end"),
                "pause_before_s": pause, "asr_confidence": h.get("confidence"),
                "similarity": round(sim, 3),
                "near_miss": bool(op == "sub" and sim >= cfg["near_miss_similarity"]),
            })
        elif op == "del":
            events.append({"word_index": i, "word": ref_words[i], "status": "omitted", "heard": None,
                           "start": None, "end": None, "pause_before_s": None, "asr_confidence": None,
                           "similarity": 0.0, "near_miss": False})
        else:
            h = hyp_words[j]
            # an extra word identical to a neighbouring heard word is a repetition. Alignment may attach the
            # reference word to either copy, so check both neighbours.
            same_prev = j > 0 and hyp_norm[j] == hyp_norm[j - 1]
            same_next = j + 1 < len(hyp_norm) and hyp_norm[j] == hyp_norm[j + 1]
            kind = "repetition" if (same_prev or same_next) else "insertion"
            # after_ref_index = last reference word aligned before this extra word (-1 = before the first)
            anchor = max([e["word_index"] for e in events], default=-1)
            extra.append({"kind": kind, "heard": h["word"], "start": h.get("start"), "end": h.get("end"),
                          "after_word_index": anchor})
    events.sort(key=lambda e: e["word_index"])
    return events, extra


def count_self_corrections(word_events, extra_words, min_distinct_wrong_words):
    """Self-corrections in one reading: reference words read correctly right after a wrong
    attempt at them ("bog ... dog" for "dog" is 1). Shared by sight words (1D, 2A-2D) and the
    Stage 3 passage, so both count the same way.

    word_events / extra_words are `word_events_from_alignment` output. The extra words heard just
    before reference word i (after_word_index == i - 1) are the attempts at it. Not wrong attempts:
      * the target itself ("dog dog": a repetition, not a correction),
      * a piece of the target ("c ... a ... t ... cat": sounding out),
      * the reference word before it ("the the dog": repeating the previous word).
    One or more tries of fewer than `min_distinct_wrong_words` different wrong words, then the
    right word, is one self-correction. That many different wrong words is whole-word guessing
    (config guessing.min_distinct_wrong_words, the same rule the assessment scorer uses), and is
    not counted here.

    Known limitation: "a piece of the target" is any run of letters inside it, so a real wrong
    word that happens to sit inside the target is dropped too ("her ... there" and "here ...
    there" count 0, not 1). Checking only the start of the word (startswith) is not enough:
    sounding out "c ... a ... t" would then give two different wrong pieces, which is guessing.
    The assessment scorer's guessing rule (backend scoring.score_speech_response) uses the same
    substring test, so a fix (pieces that build the word in order) must change both together.
    """
    ref = {e["word_index"]: norm_word(e["word"]) for e in word_events}
    count = 0
    for e in word_events:
        if e["status"] != "correct":
            continue
        i, target = e["word_index"], ref[e["word_index"]]
        previous = ref.get(i - 1)
        wrong = {
            norm_word(x["heard"])
            for x in extra_words
            if x["after_word_index"] == i - 1
        } - {"", previous}
        wrong = {w for w in wrong if w not in target}  # the target itself, or a piece of it
        if 0 < len(wrong) < min_distinct_wrong_words:
            count += 1
    return count


def passage_reading_metrics(passage_text, word_events, extra_words, long_pause_ms,
                            min_distinct_wrong_words, fallback_speech_ms=None, filler_words=()):
    """Stage 3 accuracy and Stage 4 speed and pauses from ONE reading of a passage (ASM-7).

    word_events / extra_words are `word_events_from_alignment` output for the whole passage.
      words_total     every word of the passage; words the child did not reach come back from
                      the alignment as omitted, so they count as not read correctly
      words_correct   reference words read correctly
      speech_ms       first heard word's start to the last heard word's end (every heard word:
                      read, misread or extra). With no word timings, fallback_speech_ms.
      wpm             words correct per minute of speech_ms (0 when there is no speech time)
      long_pauses     silences between consecutive heard words strictly over long_pause_ms
                      (config stage4.long_pause_ms); long_pause_total_ms is their total
      self_correction_count  count_self_corrections, the same rule as sight words
      first_word_start_s     start of the first heard word in the audio (None: no timings)

    Nothing heard but filler words (config asr.filler_words), or nothing at all, gives
    words_total 0 and every count 0: the backend's sign that the pipeline heard no reading
    (no_response), the same rule as a spoken item. A cough is not a reading of 0%.
    """
    fillers = {norm_word(f) for f in filler_words}
    said = [e["heard"] for e in word_events if e["status"] == "substituted"]
    said += [x["heard"] for x in extra_words]
    if not any(e["status"] == "correct" for e in word_events) and all(
        norm_word(w) in fillers or not norm_word(w) for w in said
    ):
        return {"words_total": 0, "words_correct": 0, "speech_ms": 0, "wpm": 0.0,
                "long_pauses": 0, "long_pause_total_ms": 0, "self_correction_count": 0,
                "first_word_start_s": None}
    words_correct = sum(1 for e in word_events if e["status"] == "correct")
    heard = [e for e in word_events if e["status"] in ("correct", "substituted")] + list(extra_words)
    timed = sorted((w for w in heard if w.get("start") is not None and w.get("end") is not None),
                   key=lambda w: w["start"])
    long_pauses, long_pause_total_ms = 0, 0
    if timed:
        speech_ms = round(1000 * (max(w["end"] for w in timed) - timed[0]["start"]))
        last_end = timed[0]["end"]
        for w in timed[1:]:
            gap_ms = round(1000 * (w["start"] - last_end))
            if gap_ms > long_pause_ms:
                long_pauses += 1
                long_pause_total_ms += gap_ms
            last_end = max(last_end, w["end"])
    else:
        speech_ms = int(fallback_speech_ms or 0)
    return {
        "words_total": len(split_reference(passage_text)),
        "words_correct": words_correct,
        "speech_ms": speech_ms,
        "wpm": round(60000 * words_correct / speech_ms, 1) if speech_ms > 0 else 0.0,
        "long_pauses": long_pauses,
        "long_pause_total_ms": long_pause_total_ms,
        "self_correction_count": count_self_corrections(word_events, extra_words,
                                                        min_distinct_wrong_words),
        "first_word_start_s": timed[0]["start"] if timed else None,
    }


# ----------------------------------------------------------------------------- fusion
def _span(evs):
    return (min(e["start"] for e in evs), max(e["end"] for e in evs)) if evs else None


def fuse(ref_words, word_events, extra_words, phone_report, cfg):
    """Combine word-level evidence with a run_pasketti_eris report. Returns (candidate_errors, suppressed)."""
    # Import classifier for visual reversal and guessing detection
    from eris import classifier as pc
    
    phone_events_by_word = defaultdict(list)
    if phone_report:
        for pe in phone_report["phone_events"]:
            phone_events_by_word[pe["word_index"]].append(pe)
    cands_by_word = defaultdict(list)
    if phone_report:
        for ce in phone_report["candidate_errors"]:
            cands_by_word[ce["word_index"]].append(ce)

    candidate_errors, suppressed = [], []

    def phone_candidate(ce, word_status, reliability, note=None):
        kind = "phonological_omission" if ce["observed"] is None else "phonological_substitution"
        out = {"type": kind, "word": ce["word"], "word_index": ce["word_index"],
               "expected": ce["expected"], "observed": ce["observed"],
               "expected_confidence": ce["expected_confidence"], "observed_confidence": ce["observed_confidence"],
               "start": ce["start"], "end": ce["end"], "word_status": word_status,
               "evidence": ["pasketti"] + (["asr"] if word_status != "unknown" else []),
               "reliability": reliability, "review_required": reliability != "high"}
        if note:
            out["note"] = note
        return out

    for we in word_events:
        wi, status = we["word_index"], we["status"]
        word_cands = cands_by_word.get(wi, [])
        low_conf = (we.get("asr_confidence") is not None and we["asr_confidence"] < cfg["low_asr_confidence"])

        if status == "omitted":
            candidate_errors.append({"type": "omission", "word": we["word"], "word_index": wi,
                                     "evidence": ["asr"], "reliability": "medium", "review_required": True,
                                     "note": "reference word not found in ASR output"})
            for ce in word_cands:
                suppressed.append({**ce, "suppressed_reason": "word_omitted"})
            continue

        if status == "substituted":
            # Hierarchical classification: check higher-level patterns first to avoid double-counting
            # IMPORTANT: Store suppressed phone evidence, don't delete it
            
            # 1. Check for visual reversal (bâ†”d, pâ†”q, wasâ†”saw)
            is_reversal_candidate, reversal_conf, reversal_reason = pc.detect_visual_reversal(
                we["word"], we["heard"], phone_evidence=word_cands
            )
            
            if is_reversal_candidate and reversal_conf == "candidate":
                candidate_errors.append({
                    "type": "visual_reversal",
                    "word": we["word"],
                    "word_index": wi,
                    "heard": we["heard"],
                    "similarity": we["similarity"],
                    "start": we["start"],
                    "end": we["end"],
                    "evidence": ["asr", "orthographic"],
                    "reliability": "candidate",  # Always requires review
                    "review_required": True,
                    "note": reversal_reason
                })
                # Suppress constituent phone errors - reversal candidate explains the pattern
                # But KEEP the phone evidence for inspection
                for ce in word_cands:
                    suppressed.append({**ce, "suppressed_reason": "word_classified_as_visual_reversal_candidate"})
                continue
            
            # 2. Check for whole-word guessing (same first letter+length, no sounding-out)
            word_phone_events = phone_events_by_word.get(wi, [])
            is_guessing_candidate, guess_conf, guess_reason = pc.detect_whole_word_guessing(
                we["word"], we["heard"], word_phone_events, cfg
            )
            
            if is_guessing_candidate and guess_conf == "candidate":
                candidate_errors.append({
                    "type": "whole_word_guessing",
                    "word": we["word"],
                    "word_index": wi,
                    "heard": we["heard"],
                    "similarity": we["similarity"],
                    "phones_decoded": sum(1 for pe in word_phone_events if pe.get("category") == "match"),
                    "total_phones": len(word_phone_events),
                    "start": we["start"],
                    "end": we["end"],
                    "evidence": ["asr", "pasketti", "orthographic"],
                    "reliability": "candidate",  # Always requires review
                    "review_required": True,
                    "note": guess_reason
                })
                # Suppress constituent phone errors - guessing candidate explains the pattern
                # But KEEP the phone evidence for inspection
                for ce in word_cands:
                    suppressed.append({**ce, "suppressed_reason": "word_classified_as_guessing_candidate"})
                continue
            
            # 3. Default: word substitution + constituent phone errors (existing logic)
            # NOTE: word_substitution is NOT one of the six assessment error types
            # It's an internal classification that coexists with phone-level errors
            candidate_errors.append({
                "type": "word_substitution",
                "word": we["word"],
                "word_index": wi,
                "heard": we["heard"],
                "similarity": we["similarity"],
                "near_miss": we["near_miss"],
                "start": we["start"],
                "end": we["end"],
                "evidence": ["asr"],
                "reliability": "low" if low_conf else "medium",
                "review_required": True,
                "note": "word_level_substitution_without_specific_pattern"
            })
            
            if we["near_miss"]:
                # Near-miss: keep phone candidates as diagnostic (child mispronounced, ASR snapped to similar word)
                for ce in word_cands:
                    candidate_errors.append(phone_candidate(
                        ce, "substituted", "medium",
                        note=f"ASR heard '{we['heard']}' (similar word); phone attribution is approximate"))
            else:
                # Far substitution: different word heard, phone alignment meaningless
                for ce in word_cands:
                    suppressed.append({**ce, "suppressed_reason": "different_word_heard_phone_alignment_unreliable"})

            if not (we["near_miss"] and word_cands):
                # No phone-level candidate was emitted for this word (none came back, or they
                # were suppressed above). word_substitution is excluded from the error profile
                # (NON_ERROR_TYPES), so without this the substitution would count as no error
                # at all. Record it as a word-level-only phonological_substitution. It has no
                # expected/observed phones because none were confirmed, so it adds nothing to
                # phone_pairs.
                candidate_errors.append({
                    "type": "phonological_substitution",
                    "word": we["word"],
                    "word_index": wi,
                    "heard": we["heard"],
                    "start": we["start"],
                    "end": we["end"],
                    "word_status": "substituted",
                    "evidence": ["asr"],
                    "reliability": "low",
                    "review_required": True,
                    "note": "word-level substitution only: no phone-level evidence was available, "
                            "so the specific sounds involved are unknown",
                })
            continue

        # status == correct
        span = _span(phone_events_by_word.get(wi, []))
        timing_ok = True
        if span and we.get("start") is not None and we.get("end") is not None:
            centre_asr = (we["start"] + we["end"]) / 2
            centre_ph = (span[0] + span[1]) / 2
            timing_ok = abs(centre_asr - centre_ph) <= cfg["timing_tolerance_s"]
        for ce in word_cands:
            reliability = "high" if (timing_ok and not low_conf) else "low"
            note = None if timing_ok else "ASR and Pasketti disagree on where this word is; alignment suspect"
            candidate_errors.append(phone_candidate(ce, "correct", reliability, note))

        # Hesitation detection (pause before word)
        if we.get("pause_before_s") is not None and we["pause_before_s"] >= cfg["long_pause_s"]:
            candidate_errors.append({
                "type": "hesitation",
                "word": we["word"],
                "word_index": wi,
                "duration_s": round(we["pause_before_s"], 3),
                "start": we.get("start"),  # Start of the word after the pause
                "evidence": ["asr"],
                "reliability": "medium",
                "review_required": False,  # Pause is objective measurement
                "note": f"pause of {we['pause_before_s']:.2f}s before word (threshold: {cfg['long_pause_s']}s)"
            })

    # Extra words: repetitions and insertions
    for ex in extra_words:
        if ex["kind"] == "repetition":
            candidate_errors.append({
                "type": "repetition",
                "heard": ex["heard"],
                "after_word_index": ex["after_word_index"],
                "start": ex["start"],
                "end": ex["end"],
                "evidence": ["asr"],
                "reliability": "medium",
                "review_required": True,  # May be normal disfluency vs. reading error
                "note": "word repeated in transcript"
            })
        else:  # insertion
            candidate_errors.append({
                "type": ex["kind"],
                "heard": ex["heard"],
                "after_word_index": ex["after_word_index"],
                "start": ex["start"],
                "end": ex["end"],
                "evidence": ["asr"],
                "reliability": "medium",
                "review_required": True
            })
    
    return candidate_errors, suppressed


# ----------------------------------------------------------------------------- ASR backends
class NemotronWordASR:
    """Nemotron (NeMo, FastConformer-RNNT) via transcribe(timestamps=True).

    Segment-level for now: the audio is a finalized reading segment. The model is the same cache-aware
    model that streams; this uses its offline path, so swapping in a true streaming loop later only
    changes this class. Timestamps are ~80 ms resolution (8x subsampling), good for word position and
    pauses, NOT for phone timing. Default is the English model, which NVIDIA recommends for
    English-only use; for nemotron-3.5-asr-streaming pass prompt='en-US'."""

    def __init__(self, model_name="nvidia/nemotron-speech-streaming-en-0.6b", device=None, prompt=None):
        import torch
        import nemo.collections.asr as nemo_asr
        self.model_name = model_name
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = nemo_asr.models.ASRModel.from_pretrained(model_name=model_name)
        self.model = self.model.to(self.device).eval()
        if prompt and hasattr(self.model, "set_inference_prompt"):
            self.model.set_inference_prompt(prompt)
        self.time_stride = 8 * float(self.model.cfg.preprocessor.window_stride)

    def transcribe_words(self, audio_16k, sr=16000):
        import soundfile as sf
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "segment.wav")
            sf.write(path, audio_16k, sr)
            out = self.model.transcribe([path], timestamps=True, batch_size=1, verbose=False)
        if isinstance(out, tuple):          # older NeMo returns (texts, ...)
            out = out[0]
        if out and isinstance(out[0], list):
            out = out[0]
        hyp = out[0]
        text = getattr(hyp, "text", hyp if isinstance(hyp, str) else "")
        words = []
        stamps = (getattr(hyp, "timestamp", None) or {}).get("word", [])
        for st in stamps:
            if "start" in st:
                start, end = st["start"], st["end"]
            else:                                              # offsets in encoder frames
                start, end = st["start_offset"] * self.time_stride, st["end_offset"] * self.time_stride
            words.append({"word": st.get("word", st.get("char", "")), "start": round(float(start), 3),
                          "end": round(float(end), 3)})
        if not words and text:                                 # no timestamps: still usable, just no timing checks
            words = [{"word": w, "start": None, "end": None} for w in text.split()]
        return {"text": text, "words": words, "model": self.model_name}


class PrecomputedWordASR:
    """Replay ASR output computed elsewhere (separate notebook, Moonshine, a streaming run) or a mock for tests.
    results: dict recording/segment key -> {"text","words"}; or a single dict used for every call."""

    def __init__(self, results, key_fn=None):
        self.results, self.key_fn, self.current_key = results, key_fn, None

    def transcribe_words(self, audio_16k, sr=16000):
        r = self.results[self.current_key] if self.current_key is not None and self.current_key in self.results else self.results
        return {**r, "model": r.get("model", "precomputed")}


# ----------------------------------------------------------------------------- pipeline
class ERISSegmentPipeline:
    """phone_fn(audio_16k, reference_text, segment_id) -> run_pasketti_eris report (pass a lambda with
    save_report=False, verbose=False)."""

    def __init__(self, word_asr, phone_fn, cfg=None):
        self.word_asr, self.phone_fn = word_asr, phone_fn
        self.cfg = {**DEFAULT_CFG, **(cfg or {})}

    def run(self, audio_16k, reference_text, segment_id):
        t_all = time.perf_counter()
        ref_words = split_reference(reference_text)
        audio_s = len(audio_16k) / 16000.0
        timing, errors = {}, {}

        def _asr():
            t = time.perf_counter()
            try:
                if self.word_asr is None:
                    return None
                return self.word_asr.transcribe_words(audio_16k)
            except Exception as e:                       # one branch failing must not kill the segment
                errors["asr"] = f"{type(e).__name__}: {e}"
                return None
            finally:
                timing["asr_s"] = round(time.perf_counter() - t, 3)

        def _phone():
            t = time.perf_counter()
            try:
                return self.phone_fn(audio_16k, reference_text, segment_id)
            except Exception as e:
                errors["phone"] = f"{type(e).__name__}: {e}"
                return None
            finally:
                timing["phone_s"] = round(time.perf_counter() - t, 3)

        if self.cfg["parallel"]:
            with ThreadPoolExecutor(max_workers=2) as ex:
                fa, fp = ex.submit(_asr), ex.submit(_phone)
                asr, phone_report = fa.result(), fp.result()
        else:
            asr, phone_report = _asr(), _phone()

        t_fuse = time.perf_counter()
        if phone_report:                                   # word_index parity check between the two branches
            for pe in phone_report["phone_events"]:
                if pe["word_index"] >= len(ref_words) or pe["word"] != ref_words[pe["word_index"]]:
                    errors["index_mismatch"] = "phone-branch word_index does not match split_reference()"
                    break

        if asr is not None:
            word_events, extra = word_events_from_alignment(ref_words, asr["words"], self.cfg)
            candidate_errors, suppressed = fuse(ref_words, word_events, extra, phone_report, self.cfg)
        else:                                              # phone-only fallback, nothing confirmed by ASR
            word_events, extra, suppressed = [], [], []
            candidate_errors = []
            if phone_report:
                for ce in phone_report["candidate_errors"]:
                    kind = "phonological_omission" if ce["observed"] is None else "phonological_substitution"
                    candidate_errors.append({"type": kind, "word": ce["word"], "word_index": ce["word_index"],
                                             "expected": ce["expected"], "observed": ce["observed"],
                                             "expected_confidence": ce["expected_confidence"],
                                             "observed_confidence": ce["observed_confidence"],
                                             "start": ce["start"], "end": ce["end"], "word_status": "unknown",
                                             "evidence": ["pasketti"], "reliability": "low",
                                             "review_required": True})
        timing["fuse_s"] = round(time.perf_counter() - t_fuse, 4)
        timing["total_s"] = round(time.perf_counter() - t_all, 3)
        timing["audio_s"] = round(audio_s, 3)
        timing["real_time_factor"] = round(timing["total_s"] / max(audio_s, 1e-6), 3)

        n_ref = max(1, len(ref_words))
        counts = defaultdict(int)
        for we in word_events:
            counts[we["status"]] += 1
        n_rep = sum(1 for x in extra if x["kind"] == "repetition")
        n_ins = len(extra) - n_rep
        wer = (counts["substituted"] + counts["omitted"] + len(extra)) / n_ref if asr is not None else None

        status = "final" if not errors else ("degraded" if (asr is not None or phone_report is not None) else "failed")
        return {
            "segment_id": segment_id, "status": status, "errors": errors,
            "reference_text": reference_text,
            "asr": None if asr is None else {"model": asr.get("model"), "transcript": asr["text"], "words": asr["words"]},
            "word_events": word_events,
            "extra_words": extra,
            "candidate_errors": candidate_errors,
            "suppressed_phone_candidates": suppressed,
            "phone_branch": None if phone_report is None else {
                "summary": phone_report["summary"],
                "phone_events": phone_report["phone_events"]},
            "summary": {
                "reference_words": len(ref_words), "wer": None if wer is None else round(wer, 4),
                "words_correct": counts["correct"], "words_substituted": counts["substituted"],
                "words_omitted": counts["omitted"], "repetitions": n_rep, "insertions": n_ins,
                "onset_latency_s": (asr["words"][0]["start"] if asr and asr["words"] else None),
                "phone_candidates_reported": sum(1 for c in candidate_errors if c["type"].startswith("phonological")),
                "phone_candidates_suppressed": len(suppressed),
                "reportable_events": len(candidate_errors),
            },
            "timing": timing,
        }


# ----------------------------------------------------------------------------- session / deadline
class ReadingSession:
    """Runs segments in order, enforces the deadline, and accumulates an evidence profile.

    deadline_s: time budget for analysing a segment before the next one must be shown (None = just measure).
    on_segment_done(result, profile): hook for the contextual bandit / intervention policy; it is only
    called when the segment status is 'final' or 'degraded', and result['deadline']['met'] tells it whether
    the evidence arrived in time. Phone evidence is stored as rates (candidates / opportunities), because
    a raw count means nothing without how often the phone was expected."""

    def __init__(self, pipeline, deadline_s=None, on_segment_done=None):
        self.pipeline, self.deadline_s, self.on_segment_done = pipeline, deadline_s, on_segment_done
        self.results = []
        self.profile = {"segments": 0, "error_profile": defaultdict(int),
                        "word_status": defaultdict(int), "word_errors": defaultdict(int),
                        "phone_opportunities": defaultdict(int), "phone_pairs": defaultdict(int),
                        "missed_deadlines": 0}

    def process_segment(self, segment_id, audio_16k, reference_text):
        res = self.pipeline.run(audio_16k, reference_text, segment_id)
        met = None if self.deadline_s is None else res["timing"]["total_s"] <= self.deadline_s
        res["deadline"] = {"budget_s": self.deadline_s, "met": met}
        if met is False:
            self.profile["missed_deadlines"] += 1
        if res["status"] != "failed":
            self._update_profile(res)
        self.results.append(res)
        if self.on_segment_done and res["status"] != "failed":
            self.on_segment_done(res, self.profile)
        return res

    def _update_profile(self, res):
        p = self.profile
        p["segments"] += 1
        for we in res["word_events"]:
            p["word_status"][we["status"]] += 1
            if we["status"] != "correct":
                p["word_errors"][we["word"].lower()] += 1
        pb = res["phone_branch"]
        if pb:
            usable = {we["word_index"] for we in res["word_events"] if we["status"] in ("correct",) or we["near_miss"]}
            for pe in pb["phone_events"]:
                if not res["word_events"] or pe["word_index"] in usable:
                    p["phone_opportunities"][pe["expected_phone"]] += 1
        # Import ERROR_TYPE_NORMALIZATION from shared module to match intervention system's
        # error type folding (phonological_omission -> phonological_substitution, since
        # Evidence Table has no interventions studied specifically for phone omissions).
        from eris.error_types import ERROR_TYPE_NORMALIZATION, NON_ERROR_TYPES
        for c in res["candidate_errors"]:
            # Tally error types with the SAME normalization used by intervention triggering,
            # so the profile counts and the intervention policy agree on what counts as one error type.
            error_type = c["type"]
            if error_type in NON_ERROR_TYPES:
                # word_substitution / insertion are raw pipeline labels, not one of the six
                # error types, so they are not part of the error profile. fuse() always pairs
                # a word_substitution with a phonological_substitution for the same word -
                # phone-confirmed for a near-miss with phone evidence, otherwise a word-level
                # only one - so the substitution is counted exactly once through that.
                # Substituted words are also tallied in word_status / word_errors above, and
                # insertions per segment in result["summary"]["insertions"].
                continue
            normalized_type = ERROR_TYPE_NORMALIZATION.get(error_type, error_type)
            p["error_profile"][normalized_type] += 1
            # A word-level-only phonological_substitution has no expected/observed phones.
            if c["type"].startswith("phonological") and "expected" in c:
                p["phone_pairs"][(c["expected"], c["observed"])] += 1

    def phone_pair_rates(self, adult_baseline=None, min_opportunities=5):
        """[(expected, observed, count, opportunities, rate, adult_rate, excess)] sorted by excess.
        adult_baseline: dict {(expected, observed): rate} from adult_baseline_pair_rates.json."""
        rows = []
        for (e, o), n in self.profile["phone_pairs"].items():
            opp = self.profile["phone_opportunities"].get(e, 0)
            if opp < min_opportunities:
                continue
            rate = n / opp
            base = (adult_baseline or {}).get((e, o), 0.0)
            rows.append((e, o, n, opp, round(rate, 3), round(base, 3), round(rate - base, 3)))
        return sorted(rows, key=lambda r: r[-1], reverse=True)


def load_adult_baseline(path):
    import json
    rows = json.load(open(path, encoding="utf-8"))
    return {(r["expected_phone"], r["predicted_phone"]): r["adult_fp_rate"] for r in rows}
