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
                       -> {"status", "candidate_errors", "transcript", "timing_s"}
    POST /mic-check    -> {"ok": true, "peak_rms"}
                        | {"ok": false, "reason": "too_quiet", "peak_rms"}
    POST /listen-item  JSON {"engine_call", "target", "item_id", "level"}
                       -> {"heard": false}
                        | {"heard": true, "task_result", "speech_ms", "pipeline_version"}

Live listening (config live_mic). /mic-check records live_mic.mic_check_s and is ok when any
block is at or above rms_threshold (a short word in a quiet room still passes). /listen-item
waits up to no_speech_timeout_s for a block at or above rms_threshold; none means
{"heard": false} (the backend scores that as no response). Once speech starts, it records until
end_of_speech_silence_s of quiet or max_item_s, then runs the matching
AssessmentEngine.administer_*: blending (1A), sight_word (1D, 2A-2D) or nonword (2E, Pasketti
only: never the word recogniser). A model failure is an HTTP error, never {"heard": false},
so a crash is never taken for a silent child. One microphone request at a time: another one
while it is busy gets 409.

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

# engine_call -> what it scores. Anything else is refused: only spoken single-word tasks are
# listened for here. administer_nonword is Pasketti only (eris_assessment/nonword.py).
LIVE_ENGINE_CALLS = {
    "administer_blending": "1A",
    "administer_sight_word": "1D, 2A-2D",
    "administer_nonword": "2E",
}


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
    max_item_s: float
    mic_check_s: float
    block_s: float

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "LiveMicSettings":
        c = config["live_mic"]
        settings = cls(**{f.name: c[f.name] for f in dataclasses.fields(cls)})
        numbers = [getattr(settings, f.name) for f in dataclasses.fields(cls)]
        if any(isinstance(v, bool) or not isinstance(v, int | float) or v <= 0 for v in numbers):
            raise ValueError(f"every live_mic setting must be a positive number, got {c!r}")
        if settings.block_s > min(settings.no_speech_timeout_s, settings.max_item_s):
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


def capture_answer(read_block: ReadBlock, s: LiveMicSettings) -> Answer | None:
    """Wait for speech, then record until it ends. None when nothing reached rms_threshold
    within no_speech_timeout_s. Time is counted in blocks read, so a real microphone (which
    delivers blocks in real time) and a fake one (instantly) behave the same."""
    frames, loud = s.block_frames, s.rms_threshold
    before: np.ndarray | None = None
    for _ in range(s.blocks(s.no_speech_timeout_s)):
        block = read_block(frames)
        if rms(block) >= loud:
            break
        before = block
    else:
        return None
    parts = ([before] if before is not None else []) + [block]  # keep the onset: one block back
    speech_blocks, quiet_blocks = 1, 0
    while (
        speech_blocks + quiet_blocks < s.blocks(s.max_item_s)
        and quiet_blocks < s.blocks(s.end_of_speech_silence_s)
    ):
        block = read_block(frames)
        parts.append(block)
        if rms(block) >= loud:
            speech_blocks += quiet_blocks + 1  # a pause inside speech is part of the answer
            quiet_blocks = 0
        else:
            quiet_blocks += 1
    return Answer(np.concatenate(parts).astype(np.float32), round(speech_blocks * s.block_s * 1000))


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
    """No microphone: silence, or 0.3 s of steady sound and then silence."""

    SPEECH_LEVEL, SPEECH_S = 0.1, 0.3

    def __init__(self, script: FakeScript, sample_rate: int) -> None:
        self.script, self.sample_rate = script, sample_rate

    @contextmanager
    def open(self, purpose: str) -> Iterator[ReadBlock]:
        speaks = self.script.mic_ok if purpose == "check" else self.script.next_answer() != "n"
        left = round(self.SPEECH_S * self.sample_rate) if speaks else 0

        def read_block(frames: int) -> np.ndarray:
            nonlocal left
            loud = min(left, frames)
            left -= loud
            return np.concatenate(
                [np.full(loud, self.SPEECH_LEVEL, np.float32), np.zeros(frames - loud, np.float32)]
            )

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

    def __getattr__(self, name: str) -> Any:
        if name not in LIVE_ENGINE_CALLS:
            raise AttributeError(name)
        self._engine.profile = self._new_profile()
        return getattr(self._engine, name)


def load_assessment_engine() -> tuple[Any, str]:
    _repo_on_path()
    from eris import __version__

    return RealEngine(), f"eris {__version__} / eris_assessment"


class FakeEngine:
    """No models: the scripted answer decides `correct`; every call is recorded."""

    SKILLS = {
        "administer_blending": ("1A", "blending"),
        "administer_sight_word": ("1D", "sight_word"),
        "administer_nonword": ("2E", "nonword_decoding"),
    }

    def __init__(self, script: FakeScript) -> None:
        self.script, self.calls = script, []

    def __getattr__(self, name: str) -> Any:
        if name not in self.SKILLS:
            raise AttributeError(name)

        def administer(audio, target, item_id, level=None):
            self.calls.append((name, target, item_id, level, audio.size))
            task, skill = self.SKILLS[name]
            correct = self.script.current == "c"
            return {"task_id": task, "skill": skill, "item": target, "correct": correct,
                    "response_time_ms": None, "signals": {"level": level},
                    "evidence": {"heard": target if correct else "zzz"},
                    "scoring_source": "fake"}

        return administer


def run_engine_call(engine: Any, call: str, audio: np.ndarray, target: str, item_id: str,
                    level: int | None) -> Any:
    """The one dispatch from engine_call to AssessmentEngine (shared by real and fake)."""
    if call == "administer_sight_word":
        return engine.administer_sight_word(audio, target, item_id, level)
    if call in ("administer_blending", "administer_nonword"):
        return getattr(engine, call)(audio, target, item_id)
    raise BadRequest(f"engine_call must be one of {sorted(LIVE_ENGINE_CALLS)}, got {call!r}")


@dataclass
class Listening:
    """What /mic-check and /listen-item need. Without it those routes do not exist."""

    settings: LiveMicSettings
    mic: Mic
    engine_loader: Callable[[], tuple[Any, str]]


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
        self._ready.wait()  # never record a child while the models cannot score the answer
        if self._engine is None:
            detail = self.live_detail or self.detail
            raise RuntimeError(f"the assessment models did not load: {detail}")
        with self._microphone("item") as read_block:
            answer = capture_answer(read_block, self.listening.settings)
            if answer is None:
                return {"heard": False}
            with self._lock:
                result = run_engine_call(self._engine, engine_call, answer.audio, target,
                                         item_id, level)
        return {"heard": True, "task_result": jsonable(result), "speech_ms": answer.speech_ms,
                "pipeline_version": self.pipeline_version}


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
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else {}

        def do_GET(self) -> None:  # noqa: N802 (http.server's name)
            if self.path != "/health":
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"status": worker.status, "detail": worker.detail,
                             "live": worker.live, "live_detail": worker.live_detail})

        def do_POST(self) -> None:  # noqa: N802
            routes = {"/assess": self._assess}
            if worker.listening is not None:
                routes |= {"/mic-check": self._mic_check, "/listen-item": self._listen_item}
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


def _live_settings() -> LiveMicSettings:
    _repo_on_path()
    from eris.assessment_config import load_assessment_config  # standard library only

    return LiveMicSettings.from_config(load_assessment_config())


def build(fake: bool, answers: list[str] | None = None,
          mic_ok: bool = True) -> tuple[Callable[[], Assess], Listening]:
    """The model loader and the live listening for a real or a fake worker."""
    settings = _live_settings()
    if fake:
        listening, _ = fake_listening(settings, answers or [], mic_ok)
        return (lambda: fake_assess), listening
    return load_eris_assess, Listening(settings, SoundDeviceMic(settings.sample_rate),
                                       load_assessment_engine)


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
