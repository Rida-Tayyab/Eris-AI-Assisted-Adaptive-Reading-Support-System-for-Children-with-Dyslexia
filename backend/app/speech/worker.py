"""The speech-model worker (SCRUM-149; production since SCRUM-150).

Turns a recorded segment into candidate_errors for POST /reading-sessions/{id}/segments/listen
(app/api/reading_sessions.py) and for the reading-session page's "Read it yourself" mode.

The backend environment has no torch/NeMo and the model environment (repo-root .venv) has no
FastAPI/SQLAlchemy, so the models run here, in their own process, on the root .venv. Standard
library + numpy only, and nothing from the app package; eris is imported when the models load,
never at import time, so the backend tests can run this server with a fake pipeline.

    GET  /health  -> {"status": "loading" | "ready" | "error", "detail": ...}
    POST /assess  JSON {"reference_text", "recording_id", "wav_base64"} (16 kHz mono PCM16)
                  -> {"status", "candidate_errors", "transcript", "timing_s"}

The models load ONCE, in a background thread started with the server (so /health answers
while they load), and the same warm pipeline serves every request, one at a time.
eris.service.assess() is the call - the same pipeline scripts/live_mic_test.py uses, without
its session wrapper, whose controller callback would duplicate submit_segment(). Audio is held
in memory for the request; nothing here writes it to disk or keeps it. (Inside the pipeline,
NeMo's transcribe() reads from a file, so eris/pipeline.py writes each recording to a
temporary directory that is removed when the call ends, on success or error.)

Run from the repo root, on the model environment:
    .venv/Scripts/python backend/app/speech/worker.py --port 8766
and point the API at it with ERIS_ASR_URL=http://127.0.0.1:8766. The reading-session page
starts it itself (`python -m demo.reading_session --web --mic`).
"""
import argparse
import base64
import io
import json
import sys
import threading
import traceback
import wave
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 16000
REPO_ROOT = Path(__file__).resolve().parents[3]  # backend/app/speech/worker.py -> the repo

Assess = Callable[[np.ndarray, str, str], dict[str, Any]]


class BadAudio(ValueError):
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
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    return value


def load_eris_assess() -> Assess:
    """The real pipeline: eris.service, warmed up once."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from eris import set_cpu_threads
    from eris.service import assess, get_pipeline

    set_cpu_threads()
    get_pipeline()  # loads the models now, not on the first request
    return assess


class Worker:
    """Holds the one pipeline. load() runs once; requests wait for it, never reload it."""

    def __init__(self, loader: Callable[[], Assess]) -> None:
        self._loader = loader
        self._assess: Assess | None = None
        self.status = "loading"
        self.detail: str | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()  # one segment through the models at a time

    def load(self) -> None:
        try:
            self._assess = self._loader()
            self.status = "ready"
        except Exception:  # reported through /health; whoever started the worker stops on it
            self.status, self.detail = "error", traceback.format_exc(limit=3)
        finally:
            self._ready.set()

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


def make_handler(worker: Worker) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: dict[str, Any]) -> None:
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:  # noqa: N802 (http.server's name)
            if self.path != "/health":
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"status": worker.status, "detail": worker.detail})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/assess":
                self._send(404, {"error": "not found"})
                return
            try:
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                audio = decode_wav(base64.b64decode(request["wav_base64"], validate=True))
                reference_text = str(request["reference_text"])
                recording_id = str(request["recording_id"])
            except (BadAudio, KeyError, TypeError, ValueError) as error:
                self._send(400, {"error": str(error)})
                return
            try:
                self._send(200, worker.assess(audio, reference_text, recording_id))
            except Exception as error:  # the pipeline failing is reported, not a dead socket
                self._send(500, {"error": f"{type(error).__name__}: {error}"})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass  # quiet: the API and the reading-session script report what matters

    return Handler


def serve(port: int, loader: Callable[[], Assess] = load_eris_assess,
          host: str = "127.0.0.1") -> tuple[HTTPServer, Worker]:
    """Start loading the models and return the (not yet serving) server."""
    worker = Worker(loader)
    threading.Thread(target=worker.load, name="eris-model-load", daemon=True).start()
    return HTTPServer((host, port), make_handler(worker)), worker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ERIS speech-model worker")
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args(argv)
    server, _ = serve(args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
