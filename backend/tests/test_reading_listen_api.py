"""SCRUM-150: POST /reading-sessions/{id}/segments/listen against the real Postgres test database.

A recorded segment goes to the speech-model worker, and the candidate_errors it returns go to
the same submit_segment() as /segments. CI has no speech models, so the worker is a fake: in
process (get_speech_client overridden), or the real worker server (app/speech/worker.py) with
a fake model loader, over real HTTP. One test runs the real models through this route; it is
opt-in (ERIS_MODEL_TESTS=1, as in test_demo_live_mic.py) and reported as skipped otherwise.
"""
import base64
import io
import os
import threading
import time
import urllib.request
import wave
from collections.abc import Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api import reading_sessions
from app.config import get_config
from app.db.models import ReadingSegment, ReadingSession
from app.db.session import get_db
from app.interventions.closing import close_reading_session
from app.main import create_app
from app.speech import worker
from app.speech.client import ASR_URL_ENV, AsrRejectedAudio, AsrUnavailable, get_speech_client
from tests.reading_helpers import SKILLS, add_assessment, count_rows, free_port

SENTENCE = "The rat went under a mat."


def wav_bytes(seconds: float = 0.5, rate: int = 16000, channels: int = 1, width: int = 2,
              fill: int = 0) -> bytes:
    frames = int(seconds * rate)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(bytes([fill]) * frames * channels * width)
    return buffer.getvalue()


def slip_on_mat(reliability: str = "medium") -> dict:
    """One error as eris/pipeline.py emits it, with fields beyond the API's named ones."""
    return {"type": "phonological_substitution", "word": "mat", "word_index": 5,
            "expected": "t", "observed": "d", "start": 1.2, "end": 1.5,
            "evidence": ["pasketti"], "reliability": reliability, "review_required": False}


class FakeSpeech:
    """Stands in for AsrClient: records what it was asked, answers what it is told; `during`
    runs inside the call, while the real worker would be busy."""

    def __init__(self) -> None:
        self.calls: list[tuple[bytes, str, str]] = []
        self.answer: dict | Exception = {"status": "final", "candidate_errors": [slip_on_mat()],
                                         "transcript": "the rat went under a mad"}
        self.during = None

    def assess(self, wav: bytes, reference_text: str, recording_id: str) -> dict:
        self.calls.append((wav, reference_text, recording_id))
        if self.during is not None:
            self.during()
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def speech() -> FakeSpeech:
    return FakeSpeech()


def _app(db_engine: Engine, speech_client) -> TestClient:
    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    if speech_client != "from-environment":
        app.dependency_overrides[get_speech_client] = lambda: speech_client
    return TestClient(app)


@pytest.fixture
def client(db_engine: Engine, speech: FakeSpeech) -> TestClient:
    return _app(db_engine, speech)


@pytest.fixture
def session_id(db_engine: Engine, child_id: int, client: TestClient) -> int:
    add_assessment(db_engine, child_id, SKILLS)
    response = client.post("/reading-sessions", json={"child_id": child_id})
    assert response.status_code == 201, response.text
    return response.json()["reading_session_id"]


def listen(client: TestClient, session: int, segment_id: str = "seg-1",
           wav: bytes | None = None, reference_text: str = SENTENCE, raw: str | None = None):
    payload = raw if raw is not None else base64.b64encode(
        wav_bytes() if wav is None else wav).decode()
    return client.post(f"/reading-sessions/{session}/segments/listen",
                       json={"segment_id": segment_id, "reference_text": reference_text,
                             "wav_base64": payload})


def stored(db_engine: Engine, session: int) -> tuple[list[ReadingSegment], int]:
    """The segment rows and the controller's segments_seen, read back from the database."""
    with Session(db_engine) as db:
        rows = list(db.scalars(select(ReadingSegment).where(
            ReadingSegment.reading_session_id == session).order_by(ReadingSegment.position)))
        seen = db.get(ReadingSession, session).controller_state_json["state"]["segments_seen"]
        return rows, seen


# --- a recording becomes a segment, through the same submit_segment() as /segments ------------


def test_a_recording_is_analysed_and_submitted_as_a_segment(client, db_engine, session_id, speech):
    recording = wav_bytes(fill=7)
    response = listen(client, session_id, wav=recording)
    assert response.status_code == 200, response.text
    body = response.json()

    # The worker got the recording as sent, the client's sentence, and the segment id.
    assert speech.calls == [(recording, SENTENCE, "seg-1")]
    # SegmentProcessed, unchanged, plus what was heard.
    assert body["reading_session_id"] == session_id
    assert (body["segment_id"], body["position"], body["replayed"]) == ("seg-1", 0, False)
    [shown] = body["interventions"]
    assert (shown["error_type"], shown["word"]) == ("phonological_substitution", "mat")
    assert shown["label"] and shown["modality"] and shown["delivery"]
    assert body["analysis"] == {"status": "final", "transcript": "the rat went under a mad",
                                "candidate_errors": [slip_on_mat()]}

    # Persisted by submit_segment(): the errors as /segments stores them (pipeline extras kept).
    [row], seen = stored(db_engine, session_id)
    assert (row.segment_id, row.position, seen) == ("seg-1", 0, 1)
    assert row.candidate_errors_json == [slip_on_mat()]
    assert [t["intervention_id"] for t in row.interventions_json] == [shown["intervention_id"]]

    # /segments sees the same stored segment: same id and errors -> its replay, same decision.
    again = client.post(f"/reading-sessions/{session_id}/segments",
                        json={"segment_id": "seg-1", "candidate_errors": [slip_on_mat()]})
    assert again.status_code == 200, again.text
    assert again.json() == {**{k: v for k, v in body.items() if k != "analysis"},
                            "replayed": True}


def test_the_production_app_serves_the_listen_route():
    assert "/reading-sessions/{reading_session_id}/segments/listen" in \
        create_app().openapi()["paths"]


@pytest.mark.parametrize("sent, kept", [(1234, 1234), (None, None), (0, None), ("12", None)])
def test_reading_time_is_stored_and_a_bad_speech_time_is_not(
    client, db_engine, session_id, speech, sent, kept,
):
    speech.answer = {"status": "final", "candidate_errors": [], "transcript": "x",
                     "speech_ms": sent}
    assert listen(client, session_id, wav=wav_bytes(seconds=1.5)).status_code == 200
    listen(client, session_id, wav=wav_bytes(seconds=0.5))  # a retry changes nothing
    [row], _ = stored(db_engine, session_id)
    assert (row.recording_ms, row.speech_ms) == (1500, kept)


def test_a_segment_sent_without_a_recording_has_no_reading_time(client, db_engine, session_id):
    response = client.post(f"/reading-sessions/{session_id}/segments",
                           json={"segment_id": "seg-1", "candidate_errors": []})
    assert response.status_code == 200, response.text
    [row], _ = stored(db_engine, session_id)
    assert (row.recording_ms, row.speech_ms) == (None, None)


def test_the_worker_finds_the_word_timings_in_the_real_pipeline_output():
    """eris.pipeline's own result, with only the recogniser replayed. If the worker looked in
    the wrong place, reading speed would silently never be stored."""
    from eris.pipeline import ERISSegmentPipeline, PrecomputedWordASR

    replay = PrecomputedWordASR({"text": "the rat", "words": [
        {"word": "the", "start": 0.4, "end": 0.6}, {"word": "rat", "start": 0.8, "end": 1.9}]})
    loaded = worker.Worker(lambda: ERISSegmentPipeline(replay, phone_fn=None).run)
    loaded.load()
    heard = loaded.assess(np.zeros(32000, dtype=np.float32), SENTENCE, "r1")
    assert heard["speech_ms"] == 1500


# --- retries and retakes ---------------------------------------------------------------------


def test_a_retried_segment_id_gets_the_stored_result_without_a_second_analysis(
    client, db_engine, session_id, speech,
):
    first = listen(client, session_id).json()
    retry = listen(client, session_id)
    assert retry.status_code == 200, retry.text
    assert retry.json() == {**first, "replayed": True, "analysis": None}
    assert len(speech.calls) == 1  # never analysed twice
    rows, seen = stored(db_engine, session_id)
    assert len(rows) == 1 and seen == 1


def test_known_behaviour_a_used_segment_id_with_different_audio_returns_the_old_result(
    client, db_engine, session_id, speech,
):
    """Documented, accepted: the audio is not kept, so a different recording sent under an id
    already used cannot be told apart from a retry, and gets the stored result. A retake must
    use a new segment_id (next test); only a faulty client reuses one."""
    first = listen(client, session_id, wav=wav_bytes(fill=1)).json()
    speech.answer = {"status": "final", "candidate_errors": [], "transcript": "different"}
    other_audio = listen(client, session_id, wav=wav_bytes(seconds=1.0, fill=9))
    assert other_audio.status_code == 200, other_audio.text
    assert other_audio.json() == {**first, "replayed": True, "analysis": None}
    assert len(speech.calls) == 1  # the different recording was never analysed
    [row], _ = stored(db_engine, session_id)
    assert row.candidate_errors_json == [slip_on_mat()]


def test_a_retake_with_a_new_segment_id_is_analysed_as_the_next_segment(
    client, db_engine, session_id, speech,
):
    listen(client, session_id, segment_id="seg-1")
    speech.answer = {"status": "final", "candidate_errors": [], "transcript": SENTENCE.lower()}
    retake = listen(client, session_id, segment_id="seg-1-take-2")
    assert retake.status_code == 200, retake.text
    assert (retake.json()["position"], retake.json()["replayed"]) == (1, False)
    assert len(speech.calls) == 2
    rows, seen = stored(db_engine, session_id)
    assert [r.segment_id for r in rows] == ["seg-1", "seg-1-take-2"] and seen == 2


# --- what the analysis said ----------------------------------------------------------------------


def test_a_degraded_analysis_is_submitted_and_reported(client, db_engine, session_id, speech):
    speech.answer = {"status": "degraded", "candidate_errors": [slip_on_mat("low")],
                     "transcript": None}
    response = listen(client, session_id)
    assert response.status_code == 200, response.text
    assert response.json()["analysis"]["status"] == "degraded"
    assert response.json()["interventions"] == []  # low reliability: not acted on
    rows, seen = stored(db_engine, session_id)
    assert len(rows) == 1 and seen == 1  # counted as a segment all the same


def test_a_failed_analysis_submits_nothing(client, db_engine, session_id, speech):
    speech.answer = {"status": "failed", "candidate_errors": [], "transcript": None}
    response = listen(client, session_id)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "analysis_failed"
    assert stored(db_engine, session_id) == ([], 0)


@pytest.mark.parametrize("answer", [
    {"status": "final", "candidate_errors": [{"type": "made_up", "reliability": "medium"}]},
    {"status": "final", "candidate_errors": [{"type": "omission"}]},  # no reliability
    {"status": "final"},
    {"status": "partial", "candidate_errors": []},
    {"candidate_errors": []},
], ids=["unknown-type", "no-reliability", "no-errors-field", "unknown-status", "no-status"])
def test_worker_output_the_api_does_not_accept_submits_nothing(
    client, db_engine, session_id, speech, answer,
):
    speech.answer = answer
    response = listen(client, session_id)
    assert response.status_code == 502, response.text
    assert response.json()["detail"]["code"] == "analysis_rejected"
    assert stored(db_engine, session_id) == ([], 0)


# --- the worker not being there ------------------------------------------------------------------


def test_no_worker_configured_is_503_and_nothing_is_stored(db_engine, session_id):
    response = listen(_app(db_engine, None), session_id)
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "speech_unavailable"
    assert stored(db_engine, session_id) == ([], 0)


@pytest.mark.parametrize(("failure", "status_code", "code"), [
    (AsrUnavailable("connection refused"), 503, "speech_unavailable"),
    (AsrUnavailable("timed out"), 503, "speech_unavailable"),
    (AsrRejectedAudio("expected 16 kHz mono"), 415, "not_wav"),
])
def test_the_worker_failing_is_reported_and_nothing_is_stored(
    client, db_engine, session_id, speech, failure, status_code, code,
):
    speech.answer = failure
    response = listen(client, session_id)
    assert response.status_code == status_code
    assert response.json()["detail"]["code"] == code
    assert stored(db_engine, session_id) == ([], 0)


# --- the recording is checked first -----------------------------------------------------------


@pytest.mark.parametrize("raw", [
    "not base64!",
    base64.b64encode(b"just some bytes").decode(),
    base64.b64encode(wav_bytes(rate=44100)).decode(),
    base64.b64encode(wav_bytes(channels=2)).decode(),
    base64.b64encode(wav_bytes(width=1)).decode(),
    base64.b64encode(wav_bytes(seconds=0)).decode(),
], ids=["not-base64", "not-wav", "44k1", "stereo", "8bit", "empty"])
def test_a_recording_in_the_wrong_format_is_refused_before_anything_else(client, speech, raw):
    # Session 999999 does not exist: the recording is refused first, without looking it up.
    response = listen(client, 999999, raw=raw)
    assert response.status_code == 415, response.text
    assert response.json()["detail"]["code"] == "not_wav"
    assert speech.calls == []


def test_the_recording_length_limit_is_the_configs(
    monkeypatch, client, db_engine, session_id, speech,
):
    config = {**get_config(), "reading_speech": {**get_config()["reading_speech"],
                                                 "max_recording_s": 1}}
    monkeypatch.setattr(reading_sessions, "get_config", lambda: config)
    too_long = listen(client, session_id, wav=wav_bytes(seconds=1.5))
    assert too_long.status_code == 413
    assert too_long.json()["detail"]["code"] == "recording_too_long"
    assert speech.calls == []
    assert listen(client, session_id, wav=wav_bytes(seconds=0.9)).status_code == 200


def test_an_oversized_upload_is_refused_without_being_decoded(client, speech):
    limit = get_config()["reading_speech"]["max_recording_s"]
    huge = "A" * (int(limit * 16000) * 2 * 2)  # valid base64 alphabet, far over the cap
    response = listen(client, 999999, raw=huge)
    assert response.status_code == 413  # not 415: never decoded or parsed
    assert speech.calls == []


def test_a_blank_reference_text_is_refused(client, session_id, speech):
    assert listen(client, session_id, reference_text="   ").status_code == 422
    assert speech.calls == []


# --- the session is checked before the worker runs -----------------------------------------------


def test_an_unknown_session_is_404_without_an_analysis(client, db_engine, speech):
    response = listen(client, 999999)
    assert response.status_code == 404
    assert speech.calls == []


def test_a_closed_session_is_409_without_an_analysis(client, db_engine, session_id, speech):
    assert client.post(f"/reading-sessions/{session_id}/close").status_code == 200
    response = listen(client, session_id)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session_not_in_progress"
    assert speech.calls == []


# --- nothing is held while the worker runs ----------------------------------------------------


def test_no_lock_or_transaction_is_held_while_the_worker_runs(
    client, db_engine, session_id, speech,
):
    seen: dict = {}

    def during():
        # Another connection takes the session row's lock at once, or fails (NOWAIT): the
        # request must not be holding it, nor sitting in an open transaction, while it waits.
        with db_engine.connect() as other:
            with other.begin():
                seen["locked"] = other.execute(text(
                    "SELECT id FROM reading_sessions WHERE id = :s FOR UPDATE NOWAIT"
                ), {"s": session_id}).scalar_one()
            seen["open_transactions"] = other.execute(text(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                "AND state LIKE 'idle in transaction%' AND pid <> pg_backend_pid()"
            )).scalar_one()

    speech.during = during
    response = listen(client, session_id)
    assert response.status_code == 200, response.text
    assert seen == {"locked": session_id, "open_transactions": 0}


def test_a_session_closed_while_the_worker_runs_takes_no_segment(
    client, db_engine, session_id, speech,
):
    def during():
        with Session(db_engine) as db:
            close_reading_session(db, session_id)
            db.commit()

    speech.during = during
    response = listen(client, session_id)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "session_not_in_progress"
    assert count_rows(db_engine, "reading_segments") == 0


# --- over real HTTP to the real worker server, with fake models -------------------------------


@pytest.fixture
def worker_url() -> Iterator[tuple[str, list]]:
    calls: list = []

    def loader():
        def assess(audio, reference_text, recording_id):
            calls.append((audio.shape, reference_text, recording_id))
            return {"status": "final", "candidate_errors": [
                {"type": "omission", "word": "a", "word_index": np.int64(4),
                 "start": np.float32(1.0), "reliability": "medium"}],
                "asr": {"transcript": "the rat went under mat", "words": [
                    {"word": "the", "start": np.float32(0.05), "end": 0.1},
                    {"word": "mat", "start": 0.15, "end": np.float32(0.2)}]},
                "timing": {"total_s": 0.25}}
        return assess

    port = free_port()
    server, _ = worker.serve(port, loader=loader)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            with urllib.request.urlopen(f"{url}/health", timeout=5) as health:
                if b'"ready"' in health.read():
                    break
            time.sleep(0.05)
        yield url, calls
    finally:
        server.shutdown()
        server.server_close()


def test_a_recording_over_real_http_to_the_worker_at_eris_asr_url(
    monkeypatch, db_engine, child_id, worker_url,
):
    """The API -> get_speech_client() (ERIS_ASR_URL) -> real worker server -> submit_segment."""
    url, calls = worker_url
    monkeypatch.setenv(ASR_URL_ENV, url)
    client = _app(db_engine, "from-environment")
    add_assessment(db_engine, child_id, SKILLS)
    session = client.post("/reading-sessions", json={"child_id": child_id}).json()
    response = listen(client, session["reading_session_id"], wav=wav_bytes(seconds=0.25))
    assert response.status_code == 200, response.text
    assert calls == [((4000,), SENTENCE, "seg-1")]
    assert response.json()["analysis"] == {
        "status": "final", "transcript": "the rat went under mat",
        "candidate_errors": [{"type": "omission", "word": "a", "word_index": 4, "start": 1.0,
                              "reliability": "medium"}]}
    # Reading time: the 0.25 s recording, and first to last word heard (0.05 s to 0.2 s).
    [row], _ = stored(db_engine, session["reading_session_id"])
    assert (row.recording_ms, row.speech_ms) == (250, 150)


# --- opt-in: the real speech models through this route ----------------------------------------


@pytest.mark.skipif(os.environ.get("ERIS_MODEL_TESTS") != "1",
                    reason="real speech models: opt-in with ERIS_MODEL_TESTS=1 (needs the "
                           "repo-root .venv with the models, and eSpeak NG)")
def test_the_real_models_through_the_listen_route(monkeypatch, db_engine, child_id):
    from demo.reading_session import DEFAULT_MODEL_PYTHON
    from demo.reading_session import asr_worker as start_asr_worker
    from tests.test_demo_live_mic import _spoken

    model_python = os.environ.get("ERIS_MODEL_PYTHON", str(DEFAULT_MODEL_PYTHON))
    with start_asr_worker(model_python, free_port(),
                          temp_dir=os.environ.get("ERIS_MODEL_TEMP_DIR")) as url:
        monkeypatch.setenv(ASR_URL_ENV, url)
        client = _app(db_engine, "from-environment")
        add_assessment(db_engine, child_id, SKILLS)
        session = client.post("/reading-sessions", json={"child_id": child_id}).json()
        started = time.monotonic()
        response = listen(client, session["reading_session_id"], wav=_spoken(SENTENCE))
        took = time.monotonic() - started
    print(f"\nreal models via /segments/listen: {response.status_code} in {took:.1f}s, "
          f"analysis={response.json().get('analysis')}")
    assert response.status_code == 200, response.text
    assert response.json()["analysis"]["status"] in ("final", "degraded")
    # The word recogniser's timings reach the database (reading speed cannot be added later).
    [row], _ = stored(db_engine, session["reading_session_id"])
    print(f"recording_ms={row.recording_ms} speech_ms={row.speech_ms}")
    assert row.speech_ms is not None and 0 < row.speech_ms <= row.recording_ms
