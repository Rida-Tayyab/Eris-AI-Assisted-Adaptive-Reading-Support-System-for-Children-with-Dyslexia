"""SCRUM-149: "Read it yourself" - a recorded sentence through the speech models and the real
segments route, in the dev/debug app only.

CI has no speech models, so these use a fake worker: in-process (get_asr overridden), or the
real worker server (app/speech/worker.py) with a fake model loader, over real HTTP. One test
runs the real models end to end; it is opt-in (ERIS_MODEL_TESTS=1, needs the repo-root .venv
with the models and eSpeak NG) and reported as skipped otherwise.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import wave
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from eris.pipeline import split_reference
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import ReadingSegment, ReadingSession
from app.db.session import get_db
from app.main import create_app
from app.speech import worker as asr_worker
from app.speech.client import AsrClient, AsrRejectedAudio, AsrUnavailable
from demo.reading_session import (
    DEFAULT_MODEL_PYTHON,
    build_segments,
    load_passage,
    main,
    seed_demo_child,
    sentence_words,
)
from demo.reading_session import (
    asr_worker as start_asr_worker,
)
from demo.web_app import MAX_WAV_BYTES, create_demo_app, get_asr
from tests.reading_helpers import free_port

SENTENCES = {seg.segment_id: seg.sentence for seg in build_segments(load_passage())}
S06 = "PASS_001-s06"  # "The rat went under a mat."


def wav_bytes(samples: np.ndarray | None = None, rate: int = 16000, channels: int = 1) -> bytes:
    if samples is None:
        samples = np.zeros(1600, dtype=np.float32)
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    if channels > 1:
        pcm = np.repeat(pcm, channels)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


def slip_on_mat(reliability: str = "medium") -> dict:
    return {"type": "phonological_substitution", "word": "mat", "word_index": 5,
            "expected": "t", "observed": "d", "start": 1.2, "end": 1.5,
            "evidence": ["pasketti"], "reliability": reliability, "review_required": False}


class FakeAsr:
    """Stands in for AsrClient: records what it was asked, answers what it is told."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, str, str]] = []
        self.answer: dict | Exception = {"status": "final", "candidate_errors": [slip_on_mat()],
                                         "transcript": "the rat went under a mad"}

    def assess(self, wav: bytes, reference_text: str, recording_id: str) -> dict:
        self.calls.append((wav, reference_text, recording_id))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def fake_asr() -> FakeAsr:
    return FakeAsr()


@pytest.fixture
def mic_client(db_engine: Engine, fake_asr: FakeAsr) -> Iterator[TestClient]:
    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_demo_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_asr] = lambda: fake_asr
    with TestClient(app) as client:
        yield client


@pytest.fixture
def session_id(db_engine: Engine, mic_client: TestClient) -> int:
    child = seed_demo_child(db_engine)
    response = mic_client.post("/reading-sessions", json={"child_id": child})
    assert response.status_code == 201, response.text
    return response.json()["reading_session_id"]


def listen(client: TestClient, session: int, segment_id: str = S06, take: int = 1,
           body: bytes | None = None):
    return client.post("/demo/listen",
                       params={"reading_session_id": session, "segment_id": segment_id,
                               "take": take},
                       content=wav_bytes() if body is None else body,
                       headers={"Content-Type": "audio/wav"})


def stored(db_engine: Engine, session: int):
    with Session(db_engine) as db:
        segments = [(s.segment_id, s.candidate_errors_json) for s in db.scalars(
            select(ReadingSegment).where(ReadingSegment.reading_session_id == session)
            .order_by(ReadingSegment.position))]
        snapshot = db.get(ReadingSession, session).controller_state_json
        return segments, snapshot["state"]["segments_seen"]


# --- the hand-off: models -> candidate_errors -> the real segments route ---------------------


def test_a_reading_goes_through_the_models_and_the_real_segments_route(
    db_engine, mic_client, fake_asr, session_id,
):
    audio = wav_bytes(np.full(3200, 0.1, dtype=np.float32))
    response = listen(mic_client, session_id, body=audio)
    assert response.status_code == 200, response.text
    body = response.json()

    # The models got the recording and the sentence text from the passage.
    assert fake_asr.calls == [(audio, SENTENCES[S06], f"{S06}-mic-1")]
    # ...and the segments route processed exactly what they found.
    assert body["segment"]["segment_id"] == f"{S06}-mic-1"
    assert body["segment"]["replayed"] is False
    [shown] = body["segment"]["interventions"]
    assert shown["error_type"] == "phonological_substitution" and shown["word"] == "mat"
    assert shown["label"] and shown["modality"] and shown["delivery"]
    assert body["candidate_errors"] == [slip_on_mat()]
    assert body["not_acted_on"] == [None]
    assert body["transcript"] == "the rat went under a mad"
    assert body["sentence_segment_id"] == S06

    assert stored(db_engine, session_id) == ([(f"{S06}-mic-1", [slip_on_mat()])], 1)


def test_the_sentence_text_comes_from_the_passage_never_the_browser(
    db_engine, mic_client, fake_asr, session_id,
):
    response = mic_client.post(
        "/demo/listen",
        params={"reading_session_id": session_id, "segment_id": S06, "take": 1,
                "reference_text": "something else entirely"},
        content=wav_bytes(), headers={"Content-Type": "audio/wav"})
    assert response.status_code == 200, response.text
    assert fake_asr.calls[0][1] == SENTENCES[S06]


def test_each_take_is_its_own_segment_and_a_retried_take_is_not_processed_twice(
    db_engine, mic_client, fake_asr, session_id,
):
    assert listen(mic_client, session_id, take=1).status_code == 200
    fake_asr.answer = {"status": "final", "candidate_errors": [], "transcript": "x"}
    second = listen(mic_client, session_id, take=2)
    assert second.status_code == 200, second.text
    assert second.json()["segment"]["segment_id"] == f"{S06}-mic-2"
    retried = listen(mic_client, session_id, take=2)  # same take, same result: a replay
    assert retried.json()["segment"]["replayed"] is True
    segments, seen = stored(db_engine, session_id)
    assert [s for s, _ in segments] == [f"{S06}-mic-1", f"{S06}-mic-2"] and seen == 2


def test_the_reasons_cover_what_live_speech_can_produce(mic_client, fake_asr, session_id):
    fake_asr.answer = {"status": "final", "transcript": "x", "candidate_errors": [
        {"type": "insertion", "heard": "um", "after_word_index": 0, "reliability": "medium"},
        {"type": "omission", "word": "a", "word_index": 4, "reliability": "low"},
        {"type": "whole_word_guessing", "word": "mat", "word_index": 5, "reliability": "low"},
        {"type": "hesitation", "word": "went", "word_index": 2, "reliability": "high"},
    ]}
    body = listen(mic_client, session_id).json()
    assert body["not_acted_on"] == [
        "not one of the six error types, so not counted",
        "below the medium bar, so not counted or acted on",
        "counted, but below the medium bar for acting on it",
        "interventions for this type are currently paused",
    ]
    assert body["segment"]["interventions"] == []


# --- refusals: nothing reaches the database --------------------------------------------------


def test_a_failed_analysis_submits_nothing(db_engine, mic_client, fake_asr, session_id):
    fake_asr.answer = {"status": "failed", "candidate_errors": [], "transcript": None}
    response = listen(mic_client, session_id)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "asr_failed"
    assert stored(db_engine, session_id) == ([], 0)


def test_models_unreachable_is_503_and_nothing_is_written(
    db_engine, mic_client, fake_asr, session_id,
):
    fake_asr.answer = AsrUnavailable("connection refused")
    response = listen(mic_client, session_id)
    assert response.status_code == 503, response.text
    assert response.json()["detail"]["code"] == "asr_unavailable"
    assert stored(db_engine, session_id) == ([], 0)


def test_model_output_the_api_does_not_accept_is_refused(
    db_engine, mic_client, fake_asr, session_id,
):
    fake_asr.answer = {"status": "final", "transcript": "x",
                       "candidate_errors": [{"type": "mumbling", "reliability": "medium"}]}
    response = listen(mic_client, session_id)
    assert response.status_code == 502, response.text
    assert response.json()["detail"]["code"] == "asr_output_rejected"
    assert stored(db_engine, session_id) == ([], 0)


@pytest.mark.parametrize(("segment_id", "body", "status", "code"), [
    ("PASS_001-s99", None, 404, "unknown_segment"),
    (S06, b"not a wav file at all", 415, "not_wav"),
    (S06, b"RIFF\0\0\0\0WAVE" + b"\0" * MAX_WAV_BYTES, 413, "recording_too_long"),
], ids=["unknown-sentence", "not-wav", "too-long"])
def test_bad_requests_never_reach_the_models(
    db_engine, mic_client, fake_asr, session_id, segment_id, body, status, code,
):
    response = listen(mic_client, session_id, segment_id=segment_id, body=body)
    assert response.status_code == status, response.text
    assert response.json()["detail"]["code"] == code
    assert fake_asr.calls == []
    assert stored(db_engine, session_id) == ([], 0)


def test_a_closed_session_is_refused_by_the_segments_route(
    db_engine, mic_client, fake_asr, session_id,
):
    assert mic_client.post(f"/reading-sessions/{session_id}/close").status_code == 200
    response = listen(mic_client, session_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "session_not_in_progress"


def test_without_mic_mode_listen_is_refused_and_the_page_is_told(db_engine):
    seed_demo_child(db_engine)

    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_demo_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_asr] = lambda: None
    client = TestClient(app)
    assert client.get("/demo/segments.json").json()["mic_available"] is False
    response = listen(client, 1)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "mic_mode_off"


def test_mic_availability_follows_the_worker_address(monkeypatch):
    monkeypatch.delenv("DEMO_ASR_URL", raising=False)
    assert get_asr() is None
    monkeypatch.setenv("DEMO_ASR_URL", "http://127.0.0.1:8766")
    assert get_asr().base_url == "http://127.0.0.1:8766"


def test_the_production_app_has_no_demo_listen_route():
    # SCRUM-150 added production's own audio route; the page's /demo/listen stays out of it.
    paths = create_app().openapi()["paths"]
    assert "/demo/listen" not in paths
    # ASM-9 added the assessment's listen route (the server's microphone, no audio in the body).
    assert sorted(p for p in paths if "listen" in p or "audio" in p) == [
        "/reading-sessions/{reading_session_id}/segments/listen",
        "/sessions/{session_id}/listen"]


# --- word_index means the same word on the page and in the pipeline --------------------------


def test_the_pipelines_word_numbering_matches_the_pages_for_every_sentence():
    for sentence in SENTENCES.values():
        assert split_reference(sentence) == sentence_words(sentence), sentence


# --- the worker (app/speech/worker.py), with a fake model loader ----------------------------


def test_the_worker_reads_only_16k_mono_pcm16_wav():
    audio = asr_worker.decode_wav(wav_bytes(np.array([0.0, 0.5, -0.5], dtype=np.float32)))
    assert audio.dtype == np.float32
    assert np.allclose(audio, [0.0, 0.5, -0.5], atol=1e-4)
    for bad in (wav_bytes(rate=8000), wav_bytes(channels=2), b"RIFF....WAVEjunk",
                wav_bytes(np.zeros(0, dtype=np.float32))):
        with pytest.raises(asr_worker.BadAudio):
            asr_worker.decode_wav(bad)


def test_numpy_values_from_the_pipeline_become_plain_json():
    value = {"a": np.float32(0.5), "b": [np.int64(3), np.array([1, 2])], "c": (np.bool_(True),)}
    assert json.dumps(asr_worker.jsonable(value)) == '{"a": 0.5, "b": [3, [1, 2]], "c": [true]}'


@pytest.fixture
def worker_server() -> Iterator[tuple[str, dict]]:
    """The real worker HTTP server on a free port, with a fake loader that counts its calls."""
    seen: dict = {"loads": 0, "calls": []}
    release = threading.Event()

    def loader():
        seen["loads"] += 1
        release.wait(5)

        def assess(audio, reference_text, recording_id):
            seen["calls"].append((audio.shape, reference_text, recording_id))
            return {"status": "final", "candidate_errors": [
                {"type": "omission", "word": "a", "word_index": np.int64(4),
                 "start": np.float32(1.0), "reliability": "medium"}],
                "asr": {"transcript": "the rat went under mat"}, "timing": {"total_s": 0.25}}
        return assess

    port = free_port()
    server, _ = asr_worker.serve(port, loader=loader)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    seen["release"] = release
    try:
        yield f"http://127.0.0.1:{port}", seen
    finally:
        release.set()
        server.shutdown()
        server.server_close()


def _health(url: str) -> dict:
    with urllib.request.urlopen(f"{url}/health", timeout=5) as response:
        return json.load(response)


def test_the_worker_loads_the_models_once_and_reports_loading_until_ready(worker_server):
    url, seen = worker_server
    assert _health(url)["status"] == "loading"
    seen["release"].set()
    for _ in range(100):
        if _health(url)["status"] == "ready":
            break
        time.sleep(0.05)
    client = AsrClient(url, timeout=10)
    first = client.assess(wav_bytes(), SENTENCES[S06], "r1")
    client.assess(wav_bytes(), SENTENCES[S06], "r2")
    assert seen["loads"] == 1  # never per request
    assert [c[1:] for c in seen["calls"]] == [(SENTENCES[S06], "r1"), (SENTENCES[S06], "r2")]
    assert first == {"status": "final", "transcript": "the rat went under mat", "timing_s": 0.25,
                     "speech_ms": None,  # this stand-in gives no word timings
                     "candidate_errors": [{"type": "omission", "word": "a", "word_index": 4,
                                           "start": 1.0, "reliability": "medium"}]}


def test_the_worker_refuses_bad_audio_and_reports_a_failed_load(worker_server):
    url, seen = worker_server
    seen["release"].set()
    with pytest.raises(AsrRejectedAudio):
        AsrClient(url, timeout=10).assess(wav_bytes(rate=44100), "x", "r")

    def broken_loader():
        raise OSError(28, "No space left on device")

    port = free_port()
    server, worker = asr_worker.serve(port, loader=broken_loader)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        for _ in range(100):
            if worker.status != "loading":
                break
            time.sleep(0.05)
        health = _health(f"http://127.0.0.1:{port}")
        assert health["status"] == "error" and "No space left" in health["detail"]
        with pytest.raises(AsrUnavailable):
            AsrClient(f"http://127.0.0.1:{port}", timeout=10).assess(wav_bytes(), "x", "r")
    finally:
        server.shutdown()
        server.server_close()


def test_a_reading_over_real_http_to_the_worker(db_engine, worker_server):
    """Dev/debug app -> real worker server (fake models) -> segments route: the wire format."""
    url, seen = worker_server
    seen["release"].set()
    child = seed_demo_child(db_engine)

    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_demo_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_asr] = lambda: AsrClient(url, timeout=10)
    client = TestClient(app)
    session = client.post("/reading-sessions", json={"child_id": child}).json()
    response = listen(client, session["reading_session_id"])
    assert response.status_code == 200, response.text
    assert response.json()["candidate_errors"][0]["word_index"] == 4
    assert seen["calls"][0][1:] == (SENTENCES[S06], f"{S06}-mic-1")


# --- the script's flags -------------------------------------------------------------------


@pytest.mark.parametrize(("argv", "message"), [
    (["--mic"], "--mic needs --web"),
    (["--web", "--model-temp-dir", "."], "--model-temp-dir only applies with --mic"),
])
def test_mic_flags_need_their_mode(capsys, argv, message):
    with pytest.raises(SystemExit):
        main(argv)
    assert message in capsys.readouterr().err


def test_the_worker_is_not_started_without_a_model_environment_or_a_real_temp_dir(tmp_path):
    with pytest.raises(RuntimeError, match="No model environment"):
        with start_asr_worker(tmp_path / "no-python.exe", free_port()):
            pass
    with pytest.raises(RuntimeError, match="is not an existing directory"):
        with start_asr_worker(Path(sys.executable), free_port(),
                              temp_dir=tmp_path / "missing"):
            pass


# --- opt-in: the real speech models, end to end ----------------------------------------------

ESPEAK = os.environ.get("ESPEAK_NG", r"C:\Program Files\eSpeak NG\espeak-ng.exe")


def _spoken(sentence: str) -> bytes:
    """eSpeak NG reading the sentence, as a 16 kHz mono WAV (it speaks at 22.05 kHz)."""
    espeak = shutil.which("espeak-ng") or ESPEAK
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "s.wav"
        subprocess.run([espeak, "-w", str(out), sentence], check=True, timeout=60)
        with wave.open(str(out), "rb") as wav:
            rate = wav.getframerate()
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    samples = pcm.astype(np.float32) / 32768.0
    target = np.linspace(0, len(samples) - 1, int(len(samples) * 16000 / rate))
    return wav_bytes(np.interp(target, np.arange(len(samples)), samples).astype(np.float32))


@pytest.mark.skipif(os.environ.get("ERIS_MODEL_TESTS") != "1",
                    reason="real speech models: opt-in with ERIS_MODEL_TESTS=1 (needs the "
                           "repo-root .venv with the models, and eSpeak NG)")
def test_the_real_models_turn_a_spoken_sentence_into_candidate_errors():
    model_python = os.environ.get("ERIS_MODEL_PYTHON", str(DEFAULT_MODEL_PYTHON))
    with start_asr_worker(model_python, free_port(),
                          temp_dir=os.environ.get("ERIS_MODEL_TEMP_DIR")) as url:
        started = time.monotonic()
        result = AsrClient(url, timeout=600).assess(_spoken(SENTENCES[S06]), SENTENCES[S06],
                                                    "opt-in")
        took = time.monotonic() - started
    print(f"\nreal models: status={result['status']} in {took:.1f}s, "
          f"transcript={result['transcript']!r}, errors={result['candidate_errors']}")
    assert result["status"] != "failed"
    assert isinstance(result["candidate_errors"], list)

