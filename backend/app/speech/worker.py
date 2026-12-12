"""The speech-model worker (SCRUM-149; production since SCRUM-150; live listening ASM-6).

Turns a recorded segment into candidate_errors for POST /reading-sessions/{id}/segments/listen
(app/api/reading_sessions.py) and for the reading-session page's "Read it yourself" mode, and
(ASM-6) listens on the laptop microphone for one spoken assessment answer and scores it with
eris_assessment, as scripts/test_live.py does.

The backend environment has no torch/NeMo and the model environment (repo-root .venv) has no
FastAPI/SQLAlchemy, so the models run here, in their own process, on the root .venv. Standard
library + numpy only, and nothing from the app package; eris and eris_assessment are imported
when the models load and sounddevice when a microphone route is first used, never at import
time, so the backend tests can run this server with fakes.

    GET  /health       -> {"status": "loading" | "ready" | "error", "detail": ..., "live": ...}
    POST /assess       JSON {"reference_text", "recording_id", "wav_base64"} (16 kHz mono PCM16)
                       -> {"status", "candidate_errors", "transcript", "speech_ms", "timing_s"}
    POST /mic-check    -> {"ok": true, "peak_rms"}
                        | {"ok": false, "reason": "too_quiet", "peak_rms"}
    POST /listen-item  JSON {"engine_call", "target", "item_id", "level"}
                       -> {"heard": false}
                        | {"heard": true, "task_result", "speech_ms", "pipeline_version", "models"}
    POST /listen-passage  JSON {"passage_text", "item_id"}
                       -> {"heard": false}
                        | {"heard": true, "passage_result", "candidate_errors", "word_events",
                           "extra_words", "speech_ms", "pipeline_version", "models"}

"models" names the two models ({"word": Nemotron's id, "phone": Pasketti's id}), so the backend
can record which model judged each answer (app/speech/assessment_converter.py, ASM-8).

Live listening (config live_mic). /mic-check records live_mic.mic_check_s and is ok when any
block is at or above rms_threshold (a short word in a quiet room still passes). /listen-item
waits up to no_speech_timeout_s for a block at or above rms_threshold; none means
{"heard": false} (the backend scores that as no response). Once speech starts, it records until
end_of_speech_silence_s of quiet or max_item_s, then runs the matching
AssessmentEngine.administer_*: blending (1A), segmenting (1B), letter_sound (1C), sight_word
(1D, 2A-2D) or nonword (2E). 1B, 1C and 2E are judged by Pasketti only, never the word
recogniser: they are sounds, not words. A child saying the sounds of a word one at a time (1B)
pauses between them, so 1B records until sounds_end_silence_s of quiet instead. A model failure
is an HTTP error, never {"heard": false}, so a crash is never taken for a silent child. One
microphone request at a time: another one while it is busy gets 409.

Passage listening (ASM-7). /listen-passage handles the microphone the same way, but once
reading starts it records until live_mic.passage_end_silence_s of quiet (a child stopping to
work out a word is still reading) or live_mic.max_passage_s. The child reads the passage ONCE:
administer_connected_text runs the models once, and Stage 3 accuracy and Stage 4 speed and
pauses both come from that one set of word events (eris.pipeline.passage_reading_metrics);
administer_fluency is never called. passage_result has the backend's PassageResultIn fields;
candidate_errors are the pipeline's, as the reading-session controller receives them.
time_to_first_speech_ms is from the start of listening to the first heard word. Sound that
gives no word but fillers (a cough, a noise) is heard but not read: words_total 0, which the
backend scores as no_response, as it does a passage sent with no result.

The models load ONCE, in a background thread started with the server (so /health answers
while they load), and the same warm models serve every request. eris.service.assess() is the
/assess call - the same pipeline scripts/live_mic_test.py uses, without its session wrapper,
whose controller callback would duplicate submit_segment(). Audio is held in memory for the
request, as a numpy array; nothing here writes it to disk or keeps it. (Inside the pipeline,
NeMo's transcribe() reads from a file, so eris writes a recording for the word recogniser to a
temporary directory that is removed when the call ends, on success or error.)

Run from the repo root, on the model environment:
    .venv/Scripts/python backend/app/speech/worker.py --port 8766
and point the API at it with ERIS_ASR_URL=http://127.0.0.1:8766. The reading-session page
starts it itself (`python -m demo.reading_session --web --mic`). Fake mode, with no microphone
and no models (for tests and UI work):
    python backend/app/speech/worker.py --fake --fake-answers c,w,n
(or ERIS_WORKER_FAKE=1 and ERIS_WORKER_FAKE_ANSWERS=c,w,n): each /listen-item takes the next
answer - c correct, w wrong, n nothing said - and ERIS_WORKER_FAKE_MIC=quiet fails /mic-check.
"""
import argparse
import base64
import dataclasses
import io
import json
import os
import sys
import threading
import traceback
import wave
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

import numpy as np

SAMPLE_RATE = 16000
REPO_ROOT = Path(__file__).resolve().parents[3]  # backend/app/speech/worker.py -> the repo
FAKE_ENV, FAKE_ANSWERS_ENV, FAKE_MIC_ENV = (
    "ERIS_WORKER_FAKE", "ERIS_WORKER_FAKE_ANSWERS", "ERIS_WORKER_FAKE_MIC",
)

Assess = Callable[[np.ndarray, str, str], dict[str, Any]]
ReadBlock = Callable[[int], np.ndarray]  # frames -> that many mono float32 samples

# engine_call -> what it scores. Anything else is refused: only spoken single-item tasks are
# listened for here. administer_segmenting, administer_letter_sound and administer_nonword are
# Pasketti only (eris_assessment/scorers.py, nonword.py).
LIVE_ENGINE_CALLS = {
    "administer_blending": "1A",
    "administer_segmenting": "1B",
    "administer_letter_sound": "1C",
    "administer_sight_word": "1D, 2A-2D",
    "administer_nonword": "2E",
}
# The passage (Stage 3 and Stage 4 from one reading) has its own route, /listen-passage.
PASSAGE_ENGINE_CALL = "administer_connected_text"


class BadAudio(ValueError):
    pass


class BadRequest(ValueError):
    pass


def decode_wav(data: bytes) -> np.ndarray:
    """16 kHz mono 16-bit PCM WAV -> float32 in [-1, 1], as eris.service.assess() expects.
    Anything else is refused: the browser converts before sending, nothing is resampled here."""
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
            frames = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError) as error:
        raise BadAudio(f"not a WAV file: {error}") from None
    if (channels, width, rate) != (1, 2, SAMPLE_RATE):
        raise BadAudio(f"expected 16 kHz mono 16-bit PCM, got {rate} Hz, {channels} channel(s), "
                       f"{8 * width}-bit")
    audio = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size == 0:
        raise BadAudio("the recording is empty")
    return audio


def jsonable(value: Any) -> Any:
    """The pipeline's result holds numpy scalars/arrays; make it plain JSON."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return jsonable(dataclasses.asdict(value))
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


def _repo_on_path() -> None:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))


def load_eris_assess() -> Assess:
    """The real pipeline: eris.service, warmed up once."""
    _repo_on_path()
    from eris import set_cpu_threads
    from eris.service import assess, get_pipeline

    set_cpu_threads()
    get_pipeline()  # loads the models now, not on the first request
    return assess


# --- live listening: settings and the capture loop (pure, no microphone) -----------------------


@dataclass(frozen=True)
class LiveMicSettings:
    """assessment_config.json live_mic."""

    sample_rate: int
    rms_threshold: float
    no_speech_timeout_s: float
    end_of_speech_silence_s: float
    sounds_end_silence_s: float
    max_item_s: float
    mic_check_s: float
    block_s: float
    passage_end_silence_s: float
    max_passage_s: float

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "LiveMicSettings":
        c = config["live_mic"]
        settings = cls(**{f.name: c[f.name] for f in dataclasses.fields(cls)})
        numbers = [getattr(settings, f.name) for f in dataclasses.fields(cls)]
        if any(isinstance(v, bool) or not isinstance(v, int | float) or v <= 0 for v in numbers):
            raise ValueError(f"every live_mic setting must be a positive number, got {c!r}")
        timeouts = (settings.no_speech_timeout_s, settings.max_item_s, settings.max_passage_s)
        if settings.block_s > min(timeouts):
            raise ValueError("live_mic.block_s must be shorter than the timeouts")
        return settings

    def blocks(self, seconds: float) -> int:
        """Whole blocks in `seconds` (at least one)."""
        return max(1, round(seconds / self.block_s))

    @property
    def block_frames(self) -> int:
        return round(self.block_s * self.sample_rate)


def rms(block: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) if block.size else 0.0


@dataclass(frozen=True)
class Answer:
    audio: np.ndarray  # mono float32, in memory only
    speech_ms: int  # from the first loud block to the last one
    onset_ms: int = 0  # from the start of listening to the first loud block
    audio_start_ms: int = 0  # from the start of listening to the first sample of `audio`


def capture_answer(read_block: ReadBlock, s: LiveMicSettings, end_silence_s: float | None = None,
                   max_s: float | None = None) -> Answer | None:
    """Wait for speech, then record until it ends. None when nothing reached rms_threshold
    within no_speech_timeout_s. Recording stops after end_silence_s of quiet or max_s of
    recording (default: one item's end_of_speech_silence_s and max_item_s; a passage passes
    its own). Time is counted in blocks read, so a real microphone (which delivers blocks in
    real time) and a fake one (instantly) behave the same."""
    end_silence_s = s.end_of_speech_silence_s if end_silence_s is None else end_silence_s
    max_s = s.max_item_s if max_s is None else max_s
    frames, loud = s.block_frames, s.rms_threshold
    before: np.ndarray | None = None
    waited = 0  # quiet blocks before the first loud one
    while True:
        if waited == s.blocks(s.no_speech_timeout_s):
            return None
        block = read_block(frames)
        if rms(block) >= loud:
            break
        before, waited = block, waited + 1
    block_ms = s.block_s * 1000
    parts = ([before] if before is not None else []) + [block]  # keep the onset: one block back
    speech_blocks, quiet_blocks = 1, 0
    while (
        speech_blocks + quiet_blocks < s.blocks(max_s)
        and quiet_blocks < s.blocks(end_silence_s)
    ):
        block = read_block(frames)
        parts.append(block)
        if rms(block) >= loud:
            speech_blocks += quiet_blocks + 1  # a pause inside speech is part of the answer
            quiet_blocks = 0
        else:
            quiet_blocks += 1
    return Answer(np.concatenate(parts).astype(np.float32), round(speech_blocks * block_ms),
                  onset_ms=round(waited * block_ms),
                  audio_start_ms=round(max(0, waited - 1) * block_ms))


@dataclass(frozen=True)
class PassageRules:
    """The scoring settings a passage reading needs (not microphone settings)."""

    long_pause_ms: float  # stage4.long_pause_ms
    min_distinct_wrong_words: int  # guessing.min_distinct_wrong_words (self-corrections)
    filler_words: tuple[str, ...] = ()  # asr.filler_words (only fillers heard = no reading)

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "PassageRules":
        _repo_on_path()
        from eris.assessment_config import guessing_min_distinct_wrong_words

        return cls(config["stage4"]["long_pause_ms"], guessing_min_distinct_wrong_words(config),
                   tuple(config["asr"]["filler_words"]))


def passage_listening_result(answer: Answer, task_result: Mapping[str, Any], passage_text: str,
                             rules: PassageRules, pipeline_version: str | None) -> dict[str, Any]:
    """The /listen-passage body from the one administer_connected_text result."""
    _repo_on_path()
    from eris.pipeline import passage_reading_metrics

    evidence = task_result.get("evidence") or {}
    events, extra = evidence.get("word_events") or [], evidence.get("extra_words") or []
    m = passage_reading_metrics(passage_text, events, extra, rules.long_pause_ms,
                                rules.min_distinct_wrong_words, fallback_speech_ms=answer.speech_ms,
                                filler_words=rules.filler_words)
    first = m["first_word_start_s"]
    to_first = (answer.onset_ms if first is None
                else answer.audio_start_ms + round(1000 * first))
    return {
        "heard": True,
        "passage_result": {
            "words_total": m["words_total"],
            "words_correct": m["words_correct"],
            "wpm": m["wpm"],
            "long_pauses": m["long_pauses"],
            "long_pause_total_ms": m["long_pause_total_ms"],
            "self_correction_count": m["self_correction_count"],
            "time_to_first_speech_ms": to_first,
            "asr_model": evidence.get("asr_model"),
            "pipeline_version": pipeline_version,
        },
        "candidate_errors": evidence.get("candidate_errors") or [],
        "word_events": events,
        "extra_words": extra,
        "speech_ms": m["speech_ms"],
        "pipeline_version": pipeline_version,
    }


def check_mic(read_block: ReadBlock, s: LiveMicSettings) -> dict[str, Any]:
    """Record mic_check_s; ok when any block reaches rms_threshold. Judged per block, as
    /listen-item is: one short word over a 2 s window must not average out to too_quiet."""
    peak = max(rms(read_block(s.block_frames)) for _ in range(s.blocks(s.mic_check_s)))
    if peak >= s.rms_threshold:
        return {"ok": True, "peak_rms": round(peak, 5)}
    return {"ok": False, "reason": "too_quiet", "peak_rms": round(peak, 5)}


# --- microphones ---------------------------------------------------------------------------------


class Mic(Protocol):
    def open(self, purpose: str) -> Any:  # a context manager yielding a ReadBlock
        ...


class SoundDeviceMic:
    """The laptop microphone. sounddevice is imported on first use, so a worker that never
    listens (the reading-session demo's /assess) does not need it installed."""

    def __init__(self, sample_rate: int) -> None:
        self.sample_rate = sample_rate

    @contextmanager
    def open(self, purpose: str) -> Iterator[ReadBlock]:
        import sounddevice as sd

        with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
            def read_block(frames: int) -> np.ndarray:
                data, _overflowed = stream.read(frames)
                return np.asarray(data[:, 0], dtype=np.float32).copy()

            yield read_block


class FakeScript:
    """Scripted answers for fake mode: c correct, w wrong, n nothing said (then c, repeating)."""

    def __init__(self, answers: list[str], mic_ok: bool = True) -> None:
        bad = [a for a in answers if a not in ("c", "w", "n")]
        if bad:
            raise ValueError(f"fake answers must be c, w or n, got {bad}")
        self._answers = list(answers)
        self.mic_ok = mic_ok
        self.current = "c"

    def next_answer(self) -> str:
        self.current = self._answers.pop(0) if self._answers else "c"
        return self.current


class FakeMic:
    """No microphone: silence, or 0.3 s of steady sound and then silence. A passage is
    1 s of sound, a 3 s pause (shorter than passage_end_silence_s) and 1 s more."""

    SPEECH_LEVEL, SPEECH_S = 0.1, 0.3
    PASSAGE = ((1.0, 0.1), (3.0, 0.0), (1.0, 0.1))  # (seconds, level)

    def __init__(self, script: FakeScript, sample_rate: int) -> None:
        self.script, self.sample_rate = script, sample_rate

    @contextmanager
    def open(self, purpose: str) -> Iterator[ReadBlock]:
        speaks = self.script.mic_ok if purpose == "check" else self.script.next_answer() != "n"
        plan = self.PASSAGE if purpose == "passage" else ((self.SPEECH_S, self.SPEECH_LEVEL),)
        sound = np.concatenate(
            [np.full(round(sec * self.sample_rate), level, np.float32) for sec, level in plan]
        ) if speaks else np.zeros(0, np.float32)
        position = 0

        def read_block(frames: int) -> np.ndarray:
            nonlocal position
            part = sound[position:position + frames]
            position += part.size
            return np.concatenate([part, np.zeros(frames - part.size, np.float32)])

        yield read_block


# --- the assessment engine -------------------------------------------------------------------


class RealEngine:
    """eris_assessment.AssessmentEngine. Its profile is not used here (the backend builds the
    profiles), so it is emptied before each answer instead of growing for the worker's life."""

    def __init__(self) -> None:
        _repo_on_path()
        from eris import models
        from eris_assessment import AssessmentEngine
        from eris_assessment.types import SkillProfile

        models.load_nemotron()  # cached: the same warm models as the /assess pipeline
        models.load_pasketti()
        self._engine, self._new_profile = AssessmentEngine(), SkillProfile
        self.models = model_names()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name == "models":
            raise AttributeError(name)
        if name not in LIVE_ENGINE_CALLS and name != PASSAGE_ENGINE_CALL:
            raise AttributeError(name)  # never administer_fluency: one model run per passage
        self._engine.profile = self._new_profile()
        return getattr(self._engine, name)


def model_names() -> dict[str, str]:
    """The ids eris.models loads by default: Nemotron (words) and Pasketti (phones)."""
    import inspect

    _repo_on_path()
    from eris import models

    def default(load: Callable[..., Any], name: str) -> str:
        return str(inspect.signature(load).parameters[name].default)

    return {"word": default(models.load_nemotron, "model_name"),
            "phone": default(models.load_pasketti, "model_id")}


def load_assessment_engine() -> tuple[Any, str]:
    _repo_on_path()
    from eris import __version__

    return RealEngine(), f"eris {__version__} / eris_assessment"


class FakeEngine:
    """No models: the scripted answer decides `correct`; every call is recorded."""

    SKILLS = {
        "administer_blending": ("1A", "blending"),
        "administer_segmenting": ("1B", "segmenting"),
        "administer_letter_sound": ("1C", "letter_sound"),
        "administer_sight_word": ("1D", "sight_word"),
        "administer_nonword": ("2E", "nonword_decoding"),
    }

    MODELS = {"word": "fake-word-asr", "phone": "fake-phone-model"}

    def __init__(self, script: FakeScript) -> None:
        self.script, self.calls = script, []
        self.models = dict(self.MODELS)

    def administer_connected_text(self, audio, passage_text, item_id):
        """Every word heard 0.4 s apart, with a 3 s pause halfway (as FakeMic's passage);
        a wrong answer misreads the first word."""
        self.calls.append((PASSAGE_ENGINE_CALL, passage_text, item_id, None, audio.size))
        _repo_on_path()
        from eris.pipeline import DEFAULT_CFG, split_reference, word_events_from_alignment

        words = split_reference(passage_text)
        heard, start = [], 0.0
        for k, word in enumerate(words):
            if k and k == len(words) // 2:
                start += 3.0
            said = "zzz" if (k == 0 and self.script.current == "w") else word
            heard.append({"word": said, "start": round(start, 3), "end": round(start + 0.3, 3)})
            start += 0.4
        events, extra = word_events_from_alignment(words, heard, DEFAULT_CFG)
        return {"task_id": "S3", "skill": "connected_text", "item": item_id, "correct": None,
                "signals": {}, "scoring_source": "fake",
                "evidence": {"word_events": events, "extra_words": extra,
                             "candidate_errors": [], "asr_model": self.MODELS["word"]}}

    def __getattr__(self, name: str) -> Any:
        if name not in self.SKILLS:
            raise AttributeError(name)

        def administer(audio, target, item_id, level=None):
            self.calls.append((name, target, item_id, level, audio.size))
            task, skill = self.SKILLS[name]
            correct = self.script.current == "c"
            said = target if correct else "zzz"
            words = [{"word": said, "start": 0.1, "end": 0.4}]
            if name == "administer_blending":
                evidence = {"heard": said, "words": words, "asr_model": self.MODELS["word"]}
            elif name == "administer_sight_word":
                event = {"word_index": 0, "word": target, "heard": said, "start": 0.1, "end": 0.4,
                         "status": "correct" if correct else "substituted"}
                evidence = {"word_events": [event], "asr_words": words, "extra_words": [],
                            "candidate_errors": [], "asr_model": self.MODELS["word"]}
            else:  # 1B, 1C, 2E: phones only, never a word transcript
                evidence = {"phone_events": [], "word_level_transcript": None}
            return {"task_id": task, "skill": skill, "item": target, "correct": correct,
                    "response_time_ms": None, "signals": {"level": level, "self_corrections": 0},
                    "evidence": evidence, "scoring_source": "fake"}

        return administer


def run_engine_call(engine: Any, call: str, audio: np.ndarray, target: str, item_id: str,
                    level: int | None) -> Any:
    """The one dispatch from engine_call to AssessmentEngine (shared by real and fake)."""
    if call == "administer_sight_word":
        return engine.administer_sight_word(audio, target, item_id, level)
    if call in ("administer_blending", "administer_segmenting", "administer_letter_sound",
                "administer_nonword"):
        return getattr(engine, call)(audio, target, item_id)
    raise BadRequest(f"engine_call must be one of {sorted(LIVE_ENGINE_CALLS)}, got {call!r}")


@dataclass
class Listening:
    """What /mic-check and /listen-item need. Without it those routes do not exist."""

    settings: LiveMicSettings
    mic: Mic
    engine_loader: Callable[[], tuple[Any, str]]
    passage_rules: PassageRules | None = None  # None: read from assessment_config.json

    def rules(self) -> PassageRules:
        if self.passage_rules is None:
            self.passage_rules = PassageRules.from_config(_load_config())
        return self.passage_rules


def fake_listening(settings: LiveMicSettings, answers: list[str],
                   mic_ok: bool = True) -> tuple[Listening, FakeEngine]:
    script = FakeScript(answers, mic_ok)
    engine = FakeEngine(script)
    return Listening(settings, FakeMic(script, settings.sample_rate),
                     lambda: (engine, "fake")), engine


def fake_assess(audio: np.ndarray, reference_text: str, recording_id: str) -> dict[str, Any]:
    return {"status": "final", "candidate_errors": [],
            "asr": {"transcript": reference_text}, "timing": {"total_s": 0.0}}


# --- the worker ----------------------------------------------------------------------------------


def speech_span_ms(words: list[dict[str, Any]] | None) -> int | None:
    """First heard word's start to the last heard word's end, the speech time the passage
    reading uses (eris.pipeline.passage_reading_metrics). None without word timings."""
    timed = [w for w in words or [] if w.get("start") is not None and w.get("end") is not None]
    if not timed:
        return None
    span = round(1000 * float(max(w["end"] for w in timed) - min(w["start"] for w in timed)))
    return span if span > 0 else None


class MicBusy(RuntimeError):
    pass


class Worker:
    """Holds the models. load() runs once; requests wait for it, never reload it."""

    def __init__(self, loader: Callable[[], Assess], listening: Listening | None = None) -> None:
        self._loader = loader
        self._assess: Assess | None = None
        self.listening = listening
        self._engine: Any = None
        self.pipeline_version: str | None = None
        self.status = "loading"
        self.detail: str | None = None
        self.live_detail: str | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()  # one recording through the models at a time
        self._mic = threading.Lock()  # one microphone request at a time (else 409)

    def load(self) -> None:
        try:
            self._assess = self._loader()
            self.status = "ready"
        except Exception:  # reported through /health; whoever started the worker stops on it
            self.status, self.detail = "error", traceback.format_exc(limit=3)
        if self.listening is not None and self.status == "ready":
            try:
                self._engine, self.pipeline_version = self.listening.engine_loader()
            except Exception:  # only the live routes go down; /assess keeps working
                self.live_detail = traceback.format_exc(limit=3)
        self._ready.set()

    @property
    def models(self) -> dict[str, str]:
        return dict(getattr(self._engine, "models", None) or {})

    @property
    def live(self) -> str:
        if self.listening is None:
            return "off"
        if not self._ready.is_set():
            return "loading"
        return "ready" if self._engine is not None else "error"

    def assess(self, audio: np.ndarray, reference_text: str, recording_id: str) -> dict[str, Any]:
        self._ready.wait()
        if self._assess is None:
            raise RuntimeError(f"the models did not load: {self.detail}")
        with self._lock:
            result = self._assess(audio, reference_text, recording_id)
        return {
            "status": result["status"],
            "candidate_errors": jsonable(result.get("candidate_errors", [])),
            "transcript": (result.get("asr") or {}).get("transcript"),
            "speech_ms": speech_span_ms((result.get("asr") or {}).get("words")),
            "timing_s": jsonable((result.get("timing") or {}).get("total_s")),
        }

    @contextmanager
    def _microphone(self, purpose: str) -> Iterator[ReadBlock]:
        if not self._mic.acquire(blocking=False):
            raise MicBusy("the microphone is busy with another request")
        try:
            with self.listening.mic.open(purpose) as read_block:
                yield read_block
        finally:
            self._mic.release()

    def mic_check(self) -> dict[str, Any]:
        with self._microphone("check") as read_block:
            return check_mic(read_block, self.listening.settings)

    def listen_item(self, engine_call: str, target: str, item_id: str,
                    level: int | None) -> dict[str, Any]:
        if engine_call not in LIVE_ENGINE_CALLS:
            raise BadRequest(
                f"engine_call must be one of {sorted(LIVE_ENGINE_CALLS)}, got {engine_call!r}"
            )
        self._wait_for_engine()
        s = self.listening.settings
        # Saying a word's sounds one at a time (1B) has pauses between them: a longer closing quiet.
        end_silence = (s.sounds_end_silence_s if engine_call == "administer_segmenting"
                       else s.end_of_speech_silence_s)
        with self._microphone("item") as read_block:
            answer = capture_answer(read_block, s, end_silence)
            if answer is None:
                return {"heard": False}
            with self._lock:
                result = run_engine_call(self._engine, engine_call, answer.audio, target,
                                         item_id, level)
        return {"heard": True, "task_result": jsonable(result), "speech_ms": answer.speech_ms,
                "pipeline_version": self.pipeline_version, "models": self.models}

    def _wait_for_engine(self) -> None:
        self._ready.wait()  # never record a child while the models cannot score the answer
        if self._engine is None:
            detail = self.live_detail or self.detail
            raise RuntimeError(f"the assessment models did not load: {detail}")

    def listen_passage(self, passage_text: str, item_id: str) -> dict[str, Any]:
        """One reading of the passage, one model run: Stage 3 and Stage 4 both come from it."""
        self._wait_for_engine()
        s, rules = self.listening.settings, self.listening.rules()
        with self._microphone("passage") as read_block:
            answer = capture_answer(read_block, s, s.passage_end_silence_s, s.max_passage_s)
            if answer is None:
                return {"heard": False}
            with self._lock:
                result = self._engine.administer_connected_text(answer.audio, passage_text,
                                                                item_id)
        return {**passage_listening_result(answer, jsonable(result), passage_text, rules,
                                           self.pipeline_version), "models": self.models}


def _listen_request(request: Any) -> tuple[str, str, str, int | None]:
    if not isinstance(request, dict):
        raise BadRequest("send a JSON object")
    try:
        call, target, item_id = request["engine_call"], request["target"], request["item_id"]
    except KeyError as missing:
        raise BadRequest(f"missing {missing}") from None
    level = request.get("level")
    if not isinstance(target, str) or not target.strip():
        raise BadRequest("target must be a non-empty string")
    if not isinstance(item_id, str | int) or isinstance(item_id, bool):
        raise BadRequest("item_id must be a string or a number")
    if level is not None and (isinstance(level, bool) or not isinstance(level, int)):
        raise BadRequest("level must be a whole number or null")
    return str(call), target, str(item_id), level


def _passage_request(request: Any) -> tuple[str, str]:
    if not isinstance(request, dict):
        raise BadRequest("send a JSON object")
    try:
        passage_text, item_id = request["passage_text"], request["item_id"]
    except KeyError as missing:
        raise BadRequest(f"missing {missing}") from None
    if not isinstance(passage_text, str) or not passage_text.strip():
        raise BadRequest("passage_text must be a non-empty string")
    if not isinstance(item_id, str | int) or isinstance(item_id, bool):
        raise BadRequest("item_id must be a string or a number")
    return passage_text, str(item_id)


def make_handler(worker: Worker) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict[str, Any]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _body(self) -> Any:
            return json.loads(self._raw) if self._raw else {}

        def do_GET(self) -> None:  # noqa: N802 (http.server's name)
            if self.path != "/health":
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"status": worker.status, "detail": worker.detail,
                             "live": worker.live, "live_detail": worker.live_detail})

        def do_POST(self) -> None:  # noqa: N802
            # Read the body first, whatever the route: on Windows, closing a socket with unread
            # data resets the connection, and the client sees an error instead of the reply.
            self._raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            routes = {"/assess": self._assess}
            if worker.listening is not None:
                routes |= {"/mic-check": self._mic_check, "/listen-item": self._listen_item,
                           "/listen-passage": self._listen_passage}
            route = routes.get(self.path)
            if route is None:
                self._send(404, {"error": "not found"})
                return
            try:
                route()
            except MicBusy as error:
                self._send(409, {"error": str(error)})
            except BadRequest as error:
                self._send(400, {"error": str(error)})
            except Exception as error:  # a model or device failing is reported, never "not heard"
                self._send(500, {"error": f"{type(error).__name__}: {error}"})

        def _assess(self) -> None:
            try:
                request = self._body()
                audio = decode_wav(base64.b64decode(request["wav_base64"], validate=True))
                reference_text = str(request["reference_text"])
                recording_id = str(request["recording_id"])
            except (BadAudio, KeyError, TypeError, ValueError) as error:
                raise BadRequest(str(error)) from None
            self._send(200, worker.assess(audio, reference_text, recording_id))

        def _mic_check(self) -> None:
            self._send(200, worker.mic_check())

        def _listen_item(self) -> None:
            try:
                request = self._body()
            except ValueError as error:
                raise BadRequest(f"not JSON: {error}") from None
            self._send(200, worker.listen_item(*_listen_request(request)))

        def _listen_passage(self) -> None:
            try:
                request = self._body()
            except ValueError as error:
                raise BadRequest(f"not JSON: {error}") from None
            self._send(200, worker.listen_passage(*_passage_request(request)))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass  # quiet: the API and the reading-session script report what matters

    return Handler


class _Server(ThreadingHTTPServer):
    daemon_threads = True  # shutdown() never waits behind a long listen


def serve(port: int, loader: Callable[[], Assess] = load_eris_assess,
          host: str = "127.0.0.1",
          listening: Listening | None = None) -> tuple[ThreadingHTTPServer, Worker]:
    """Start loading the models and return the (not yet serving) server. Requests are served
    on their own threads, so /health answers during a listen and a second microphone request
    gets 409; the models still take one recording at a time."""
    worker = Worker(loader, listening)
    threading.Thread(target=worker.load, name="eris-model-load", daemon=True).start()
    return _Server((host, port), make_handler(worker)), worker


def _load_config() -> dict[str, Any]:
    _repo_on_path()
    from eris.assessment_config import load_assessment_config  # standard library only

    return load_assessment_config()


def build(fake: bool, answers: list[str] | None = None,
          mic_ok: bool = True) -> tuple[Callable[[], Assess], Listening]:
    """The model loader and the live listening for a real or a fake worker."""
    config = _load_config()
    settings, rules = LiveMicSettings.from_config(config), PassageRules.from_config(config)
    if fake:
        listening, _ = fake_listening(settings, answers or [], mic_ok)
        listening.passage_rules = rules
        return (lambda: fake_assess), listening
    return load_eris_assess, Listening(settings, SoundDeviceMic(settings.sample_rate),
                                       load_assessment_engine, rules)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ERIS speech-model worker")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--fake", action="store_true", default=os.environ.get(FAKE_ENV) == "1",
                        help=f"no microphone and no models (or {FAKE_ENV}=1)")
    parser.add_argument("--fake-answers", default=os.environ.get(FAKE_ANSWERS_ENV, ""),
                        help="comma-separated c/w/n, one per /listen-item")
    args = parser.parse_args(argv)
    answers = [a.strip() for a in args.fake_answers.split(",") if a.strip()]
    loader, listening = build(args.fake, answers, os.environ.get(FAKE_MIC_ENV) != "quiet")
    server, _ = serve(args.port, loader, listening=listening)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
