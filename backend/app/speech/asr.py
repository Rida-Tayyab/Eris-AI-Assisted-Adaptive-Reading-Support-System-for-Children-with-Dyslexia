"""Speech recognition behind one swappable interface (D3-2).

    backend.transcribe(audio, mode, expected_text=None) -> ASRResult

`mode` is `word` (one short word, real or made up) or `passage` (continuous reading). An
ASRResult holds the words heard with start/end times (ms, relative to the clip passed in) and a
confidence from 0 to 1, the free transcript, the model name and version, and the processing time.

Backends:
- `FakeASR`: scripted results looked up by key. Every test uses it; no model, no network.
- `RealASR`: one pre-trained model, chosen in assessment_config.json (`asr_backend.models`) and
  the ASR_MODEL setting. Engines: `wav2vec2_ctc` (default) and `faster_whisper`. Models load once
  (at startup, see app.main) and run one request at a time.

General speech models tend to "correct" what a child said into a real word, and to drop
repetitions and hesitations. So in word mode the wav2vec2 engine also scores how well the audio
fits the *expected* word (forced alignment, `expected_fit`), and `judged_for_scoring` uses that
fit rather than trusting the free transcript alone. A made-up word read correctly stays that word;
it is never swapped for a real one. In passage mode the expected text is aligned to the audio for
per-word timing and confidence (`alignment`); comparing what was read with the text is D3-3.

`pipeline_version()` names the model, its version and this analysis code; it is stored with
every result so results can be reproduced. Bump ANALYSIS_VERSION whenever this file changes
what a result means.
"""
import json
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import numpy as np

ANALYSIS_VERSION = "asr-1"

__all__ = [
    "ANALYSIS_VERSION",
    "ASRBackend",
    "ASRConfigError",
    "ASRMode",
    "ASRResult",
    "ASRWord",
    "FakeASR",
    "FakeASRKeyError",
    "RealASR",
    "judged_for_scoring",
    "load_fake_results",
    "make_asr_backend",
    "pipeline_version",
    "to_speech_words",
]


class ASRMode(StrEnum):
    WORD = "word"
    PASSAGE = "passage"


class ASRConfigError(ValueError):
    """ASR_BACKEND / ASR_MODEL name something that does not exist (raised at startup)."""


class FakeASRKeyError(LookupError):
    """FakeASR has no scripted result for this key."""


@dataclass(frozen=True)
class ASRWord:
    word: str
    start_ms: int
    end_ms: int
    confidence: float  # 0 to 1

    def __post_init__(self) -> None:
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be between 0 and 1, got {self.confidence}")
        if self.end_ms < self.start_ms:
            raise ValueError("end_ms is before start_ms")


@dataclass(frozen=True)
class ASRResult:
    words: tuple[ASRWord, ...]
    transcript: str
    model_name: str
    model_version: str
    processing_ms: int
    mode: ASRMode = ASRMode.WORD
    expected_text: str | None = None
    # Word mode: how well the audio fits the expected word (0-1); None if the engine has none.
    expected_fit: float | None = None
    # Passage mode: the expected words, timed by forced alignment, with a fit per word.
    alignment: tuple[ASRWord, ...] = ()

    @property
    def pipeline_version(self) -> str:
        return pipeline_version(self.model_name, self.model_version)

    def shifted(self, offset_ms: int) -> "ASRResult":
        """The same result with every time moved by offset_ms (trimmed clip -> recording)."""
        if not offset_ms:
            return self

        def move(words: Sequence[ASRWord]) -> tuple[ASRWord, ...]:
            return tuple(replace(w, start_ms=w.start_ms + offset_ms, end_ms=w.end_ms + offset_ms)
                         for w in words)

        return replace(self, words=move(self.words), alignment=move(self.alignment))

    def details(self) -> dict[str, Any]:
        """What is stored next to the score in asr_json (results only, never audio)."""
        out: dict[str, Any] = {
            "transcript": self.transcript,
            "model_version": self.model_version,
            "processing_ms": self.processing_ms,
        }
        if self.expected_fit is not None:
            out["expected_fit"] = round(self.expected_fit, 3)
        return out


def pipeline_version(model_name: str, model_version: str) -> str:
    return f"{model_name}@{model_version}+{ANALYSIS_VERSION}"


class ASRBackend(Protocol):
    model_name: str
    model_version: str

    def transcribe(self, audio: Any, mode: ASRMode | str,
                   expected_text: str | None = None) -> ASRResult: ...

    def pipeline_version(self) -> str: ...


# --- Text helpers ------------------------------------------------------------------------------


def normalise(text: str) -> str:
    """Lower case, letters/digits/apostrophes only, single spaces (same idea as D2-1)."""
    return " ".join(re.sub(r"[^\w\s']|_", " ", text.lower()).split())


def _clip01(x: float) -> float:
    return float(min(1.0, max(0.0, x)))


# --- Scoring support ---------------------------------------------------------------------------


def judged_for_scoring(result: ASRResult, word_fit_cfg: Mapping[str, Any]) -> tuple[ASRWord, ...]:
    """The words D2-1 should judge for a word-mode result.

    - No fit score (the engine has none): the free words as heard.
    - fit >= accept_min: the child said the expected word, whatever the free transcript made of
      it (a model often turns a made-up word into a real one). One word, spanning what was heard.
    - fit < reject_max: the audio clearly does not fit the expected word; the free words are kept
      as heard (a different word is evidence of a different answer).
    - In between: not sure. Every word keeps at most the fit as its confidence, so D2-1 finds it
      too unsure to score (low_confidence: retried, never counted wrong) rather than marking a
      correct answer wrong. This needs accept_min <= asr.min_confidence.
    """
    fit, expected = result.expected_fit, result.expected_text
    if result.mode != ASRMode.WORD or fit is None or not expected:
        return result.words
    fit = _clip01(fit)
    if fit >= float(word_fit_cfg["accept_min"]):
        span = result.words or result.alignment
        start = min((w.start_ms for w in span), default=0)
        end = max((w.end_ms for w in span), default=start)
        return (ASRWord(normalise(expected), start, end, fit),)
    if fit < float(word_fit_cfg["reject_max"]):
        return result.words
    return tuple(replace(w, confidence=min(w.confidence, fit)) for w in result.words)


def to_speech_words(words: Sequence[ASRWord]):
    """ASRWord (ms) -> D2-1 SpeechWord (seconds), keeping text, timing and confidence."""
    from app.assessment.scoring import SpeechWord

    return [SpeechWord(w.word, w.start_ms / 1000, w.end_ms / 1000, w.confidence) for w in words]


# --- FakeASR -----------------------------------------------------------------------------------


def _word_from_json(d: Mapping[str, Any]) -> ASRWord:
    return ASRWord(str(d["word"]), int(d["start_ms"]), int(d["end_ms"]), float(d["confidence"]))


def result_from_json(d: Mapping[str, Any]) -> ASRResult:
    return ASRResult(
        words=tuple(_word_from_json(w) for w in d.get("words", [])),
        transcript=str(d.get("transcript", " ".join(w["word"] for w in d.get("words", [])))),
        model_name=str(d.get("model_name", "fake")),
        model_version=str(d.get("model_version", "1")),
        processing_ms=int(d.get("processing_ms", 0)),
        mode=ASRMode(d.get("mode", "word")),
        expected_text=d.get("expected_text"),
        expected_fit=d.get("expected_fit"),
        alignment=tuple(_word_from_json(w) for w in d.get("alignment", [])),
    )


def load_fake_results(path: str | Path) -> dict[str, ASRResult]:
    """A JSON file {key: result} -> scripted results for FakeASR."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {key: result_from_json(value) for key, value in data["results"].items()}


SCRIPTED_RESULTS_PATH = Path(__file__).with_name("fake_asr_results.json")


def default_key(mode: ASRMode | str, expected_text: str | None) -> str:
    return f"{ASRMode(mode)}:{normalise(expected_text or '')}"


class FakeASR:
    """Deterministic ASR: results are scripted per key (default key: '<mode>:<expected text>').

    An unknown key raises FakeASRKeyError, unless a fallback is given (FakeASR.echo() hears the
    expected text, for development runs of the app)."""

    model_name = "fake"

    def __init__(
        self,
        results: Mapping[str, ASRResult] | None = None,
        *,
        model_version: str = "1",
        key_fn: Callable[[ASRMode, str | None], str] = default_key,
        fallback: Callable[[Any, ASRMode, str | None], ASRResult] | None = None,
    ) -> None:
        self.results = dict(results or {})
        self.model_version = model_version
        self.key_fn = key_fn
        self.fallback = fallback
        self.calls: list[str] = []

    @classmethod
    def from_file(cls, path: str | Path, **kwargs: Any) -> "FakeASR":
        return cls(load_fake_results(path), **kwargs)

    @classmethod
    def echo(cls, results: Mapping[str, ASRResult] | None = None) -> "FakeASR":
        fake = cls(results)
        fake.fallback = fake._echo
        return fake

    def pipeline_version(self) -> str:
        return pipeline_version(self.model_name, self.model_version)

    def transcribe(self, audio: Any, mode: ASRMode | str, expected_text: str | None = None,
                   *, key: str | None = None) -> ASRResult:
        mode = ASRMode(mode)
        key = key or self.key_fn(mode, expected_text)
        self.calls.append(key)
        if key in self.results:
            found = self.results[key]
            return replace(found, mode=mode, expected_text=found.expected_text or expected_text)
        if self.fallback is not None:
            return self.fallback(audio, mode, expected_text)
        known = ", ".join(sorted(self.results)) or "none"
        raise FakeASRKeyError(f"FakeASR has no scripted result for key {key!r} (known: {known})")

    def _echo(self, audio: Any, mode: ASRMode, expected_text: str | None) -> ASRResult:
        """Hear exactly the expected text, spread over the speech in the clip."""
        words = (expected_text or "").split()
        total = int(getattr(audio, "speech_duration_ms", 0) or 0)
        lead = max(0, int(getattr(audio, "time_to_first_speech_ms", 0) or 0)
                   - int(getattr(audio, "trim_offset_ms", 0) or 0))
        step = total / len(words) if words else 0
        heard = tuple(
            ASRWord(w, int(lead + i * step), int(lead + (i + 1) * step), 0.9)
            for i, w in enumerate(words)
        )
        return ASRResult(
            words=heard, transcript=" ".join(words), model_name=self.model_name,
            model_version=self.model_version, processing_ms=0, mode=mode,
            expected_text=expected_text,
            expected_fit=0.9 if mode == ASRMode.WORD and words else None,
            alignment=heard if mode == ASRMode.PASSAGE else (),
        )


# --- RealASR -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelSpec:
    name: str  # key in asr_backend.models
    engine: str  # wav2vec2_ctc | faster_whisper
    hf_id: str
    revision: str
    options: Mapping[str, Any] = field(default_factory=dict)


def _samples(audio: Any) -> np.ndarray:
    """PreparedAudio (its trimmed clip), a WAV path, or float samples at 16 kHz."""
    from app.speech.audio import read_wav_samples

    if isinstance(audio, np.ndarray):
        return audio.astype(np.float32)
    path = getattr(audio, "path", audio)
    if path is None:
        return np.zeros(0, dtype=np.float32)
    return read_wav_samples(Path(path))


class RealASR:
    """One pre-trained model. load() once at startup; transcribe() runs one call at a time."""

    def __init__(self, spec: ModelSpec, asr_cfg: Mapping[str, Any], *,
                 local_files_only: bool = False) -> None:
        if spec.engine not in _ENGINES:
            raise ASRConfigError(
                f"asr_backend.models.{spec.name}.engine must be one of {sorted(_ENGINES)}, "
                f"got {spec.engine!r}"
            )
        self.spec = spec
        self.cfg = asr_cfg
        self.local_files_only = local_files_only
        self.model_name = spec.name
        self.model_version = spec.revision
        self._engine: Any = None
        self._lock = threading.Lock()

    def pipeline_version(self) -> str:
        return pipeline_version(self.model_name, self.model_version)

    @property
    def loaded(self) -> bool:
        return self._engine is not None

    def load(self) -> None:
        with self._lock:
            if self._engine is None:
                self._engine = _ENGINES[self.spec.engine](self.spec, self.cfg,
                                                          self.local_files_only)

    def transcribe(self, audio: Any, mode: ASRMode | str,
                   expected_text: str | None = None) -> ASRResult:
        mode = ASRMode(mode)
        self.load()
        samples = _samples(audio)
        with self._lock:
            t0 = time.perf_counter()
            words, transcript, fit, alignment = self._engine.run(samples, mode, expected_text)
            ms = int((time.perf_counter() - t0) * 1000)
        return ASRResult(
            words=tuple(words), transcript=transcript, model_name=self.model_name,
            model_version=self.model_version, processing_ms=ms, mode=mode,
            expected_text=expected_text, expected_fit=fit, alignment=tuple(alignment),
        )


class _Wav2Vec2CTC:
    """Character CTC model (wav2vec 2.0). No language model, so it writes what it hears letter by
    letter instead of snapping to dictionary words. Frames are 20 ms."""

    def __init__(self, spec: ModelSpec, cfg: Mapping[str, Any], local_files_only: bool) -> None:
        import torch
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

        self.torch = torch
        kw = {"revision": spec.revision, "local_files_only": local_files_only}
        self.processor = Wav2Vec2Processor.from_pretrained(spec.hf_id, **kw)
        self.model = Wav2Vec2ForCTC.from_pretrained(spec.hf_id, **kw).eval()
        vocab = self.processor.tokenizer.get_vocab()
        self.id_to_token = {i: t for t, i in vocab.items()}
        self.token_to_id = vocab
        self.blank = int(self.processor.tokenizer.pad_token_id)
        self.delim = vocab.get(self.processor.tokenizer.word_delimiter_token, None)
        self.upper = all(t.upper() == t for t in vocab if len(t) == 1)
        self.rate = 16000
        self.frame_s = float(np.prod(self.model.config.conv_stride)) / self.rate
        self.chunk_s = float(cfg["chunk_s"])
        self.overlap_s = float(cfg["chunk_overlap_s"])
        self.pad_ms = int(cfg["pad_ms"])

    # Log-probabilities per frame, chunked so long passages fit in memory.
    def _log_probs(self, x: np.ndarray) -> np.ndarray:
        torch = self.torch
        n_frames = int(len(x) / self.rate / self.frame_s)
        if n_frames == 0:
            return np.zeros((0, len(self.id_to_token)), dtype=np.float32)
        chunk, over = int(self.chunk_s * self.rate), int(self.overlap_s * self.rate)
        out = []
        start = 0
        while start < len(x):
            lo, hi = max(0, start - over), min(len(x), start + chunk + over)
            inputs = self.processor(x[lo:hi], sampling_rate=self.rate, return_tensors="pt")
            with torch.inference_mode():
                logits = self.model(inputs.input_values).logits[0]
            lp = torch.log_softmax(logits, dim=-1).numpy()
            skip = int(round((start - lo) / self.rate / self.frame_s))
            keep = int(round((min(start + chunk, len(x)) - start) / self.rate / self.frame_s))
            out.append(lp[skip:skip + keep])
            start += chunk
        return np.concatenate(out)[:n_frames] if out else np.zeros((0, 1), np.float32)

    def _tokens(self, text: str) -> tuple[list[int], list[tuple[str, int, int]]]:
        """Expected text -> letter token ids, and each word's (text, first token, last token).
        Word gaps are not tokens: the model's word delimiter is treated as silence."""
        ids: list[int] = []
        spans: list[tuple[str, int, int]] = []
        for word in text.split():
            letters = [c for c in (word.upper() if self.upper else word)
                       if c in self.token_to_id and self.token_to_id[c] not in (self.blank,
                                                                                 self.delim)]
            if not letters:
                continue
            first = len(ids)
            ids.extend(self.token_to_id[c] for c in letters)
            spans.append((word, first, len(ids) - 1))
        return ids, spans

    def _greedy(self, lp: np.ndarray) -> list[ASRWord]:
        best = lp.argmax(axis=1)
        words: list[ASRWord] = []
        chars, frames, probs = [], [], []
        prev = self.blank

        def flush() -> None:
            if chars:
                words.append(ASRWord(
                    "".join(chars).lower(), int(frames[0] * self.frame_s * 1000),
                    int((frames[-1] + 1) * self.frame_s * 1000), _clip01(float(np.mean(probs))),
                ))
            chars.clear(), frames.clear(), probs.clear()

        for t, tok in enumerate(best):
            tok = int(tok)
            if tok == self.blank:
                prev = tok
                continue
            if tok == self.delim:
                flush()
            elif tok != prev:
                chars.append(self.id_to_token[tok])
                frames.append(t)
                probs.append(float(np.exp(lp[t, tok])))
            else:
                frames.append(t)
                probs.append(float(np.exp(lp[t, tok])))
            prev = tok
        flush()
        return words

    def run(self, x: np.ndarray, mode: ASRMode, expected: str | None):
        # Short clips are recognised better with some silence around them; times are shifted
        # back afterwards.
        pad = np.zeros(self.rate * self.pad_ms // 1000, dtype=np.float32)
        lp = self._log_probs(np.concatenate([pad, x, pad]))
        words = _shift(self._greedy(lp), -self.pad_ms, len(x) * 1000 // self.rate)
        transcript = " ".join(w.word for w in words)
        fit, alignment = None, []
        if expected:
            ids, spans = self._tokens(expected)
            # Silence may be written as blank or as the word delimiter: score both as silence.
            silence = lp.copy()
            if self.delim is not None:
                silence[:, self.blank] = np.logaddexp(lp[:, self.blank], lp[:, self.delim])
                silence[:, self.delim] = -1e30
            path, forced_lp = ctc_forced_align(silence, ids, self.blank)
            if path is None:
                fit = 0.0
            else:
                free_lp = float(silence.max(axis=1).sum())
                # Per expected letter, how much less likely the expected text is than the best
                # free reading: 1 when they agree, towards 0 as they differ.
                fit = _clip01(float(np.exp((forced_lp - free_lp) / max(1, len(ids)))))
                if mode == ASRMode.PASSAGE:
                    alignment = _shift(_aligned_words(silence, path, ids, spans, self.frame_s),
                                       -self.pad_ms, len(x) * 1000 // self.rate)
        return words, transcript, fit if mode == ASRMode.WORD else None, alignment


def _shift(words: Sequence[ASRWord], offset_ms: int, length_ms: int) -> list[ASRWord]:
    def at(t: int) -> int:
        return min(max(0, t + offset_ms), length_ms)

    return [replace(w, start_ms=at(w.start_ms), end_ms=at(w.end_ms)) for w in words]


def ctc_forced_align(lp: np.ndarray, ids: Sequence[int], blank: int):
    """Viterbi CTC alignment of token ids to frame log-probabilities.

    Returns (token index per frame, or -1 for blank; total log-probability), or (None, -inf)
    when the clip has too few frames for the text."""
    T, L = lp.shape[0], len(ids)
    if L == 0 or T == 0:
        return None, float("-inf")
    S = 2 * L + 1
    z = np.full(S, blank, dtype=np.int64)
    z[1::2] = ids
    # A skip from s-2 to s is allowed into a token that differs from the one before it.
    skip = np.zeros(S, dtype=bool)
    skip[3::2] = np.asarray(ids[1:]) != np.asarray(ids[:-1])
    neg = -1e30
    dp = np.full(S, neg)
    dp[0], dp[1] = lp[0, z[0]], lp[0, z[1]]
    back = np.zeros((T, S), dtype=np.int8)
    for t in range(1, T):
        stay = dp
        step = np.concatenate([[neg], dp[:-1]])
        jump = np.where(skip, np.concatenate([[neg, neg], dp[:-2]]), neg)
        stacked = np.stack([stay, step, jump])
        choice = stacked.argmax(axis=0)
        dp = stacked[choice, np.arange(S)] + lp[t, z]
        back[t] = choice
    end = S - 1 if dp[S - 1] >= dp[S - 2] else S - 2
    total = float(dp[end])
    if total <= neg / 2:
        return None, float("-inf")
    states = np.empty(T, dtype=np.int64)
    s = end
    for t in range(T - 1, -1, -1):
        states[t] = s
        s -= int(back[t, s])
    path = np.where(states % 2 == 1, (states - 1) // 2, -1)
    return path, total


def _aligned_words(lp, path, ids, spans, frame_s) -> list[ASRWord]:
    out = []
    for word, first, last in spans:
        frames = np.nonzero((path >= first) & (path <= last))[0]
        if len(frames) == 0:
            continue
        conf = float(np.exp(np.mean([lp[t, ids[path[t]]] for t in frames])))
        out.append(ASRWord(word, int(frames[0] * frame_s * 1000),
                           int((frames[-1] + 1) * frame_s * 1000), _clip01(conf)))
    return out


class _FasterWhisper:
    """Whisper (CTranslate2). Strong on real words, but it tends to turn made-up or misread words
    into real ones and has no fit score for the expected word (expected_fit stays None)."""

    def __init__(self, spec: ModelSpec, cfg: Mapping[str, Any], local_files_only: bool) -> None:
        from faster_whisper import WhisperModel
        from huggingface_hub import snapshot_download

        path = snapshot_download(spec.hf_id, revision=spec.revision,
                                 local_files_only=local_files_only)
        self.model = WhisperModel(path, device="cpu",
                                  compute_type=spec.options.get("compute_type", "int8"))
        self.language = cfg["language"]
        self.beam_size = int(spec.options.get("beam_size", 5))

    def run(self, x: np.ndarray, mode: ASRMode, expected: str | None):
        segments, _ = self.model.transcribe(
            x, language=self.language, beam_size=self.beam_size, word_timestamps=True,
            condition_on_previous_text=False, vad_filter=False,
        )
        words = []
        for seg in segments:
            for w in seg.words or []:
                text = normalise(w.word)
                if text:
                    words.append(ASRWord(text, int(w.start * 1000), int(max(w.end, w.start) * 1000),
                                         _clip01(float(w.probability))))
        return words, " ".join(w.word for w in words), None, []


_ENGINES: dict[str, Callable[..., Any]] = {
    "wav2vec2_ctc": _Wav2Vec2CTC,
    "faster_whisper": _FasterWhisper,
}


# --- Selection ---------------------------------------------------------------------------------

BACKENDS = ("fake", "real")


def model_spec(asr_cfg: Mapping[str, Any], name: str | None) -> ModelSpec:
    name = name or asr_cfg["default_model"]
    models = asr_cfg["models"]
    if name not in models:
        raise ASRConfigError(
            f"ASR_MODEL {name!r} is not in asr_backend.models (known: {', '.join(sorted(models))})"
        )
    m = models[name]
    return ModelSpec(name=name, engine=m["engine"], hf_id=m["hf_id"], revision=m["revision"],
                     options=m.get("options", {}))


def make_asr_backend(backend: str, model: str | None, asr_cfg: Mapping[str, Any], *,
                     fake_results: str | Path | None = None,
                     local_files_only: bool = False) -> ASRBackend:
    """ASR_BACKEND=fake|real (and ASR_MODEL) -> a backend. Nothing is loaded yet."""
    name = (backend or "").strip().lower()
    if name == "fake":
        results = load_fake_results(fake_results) if fake_results else None
        return FakeASR.echo(results)
    if name == "real":
        return RealASR(model_spec(asr_cfg, model), asr_cfg, local_files_only=local_files_only)
    raise ASRConfigError(f"ASR_BACKEND must be one of {', '.join(BACKENDS)}, got {backend!r}")
