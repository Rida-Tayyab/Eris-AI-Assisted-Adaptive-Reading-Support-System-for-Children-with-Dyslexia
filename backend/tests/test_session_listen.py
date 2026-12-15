"""ASM-9: the assessment's mic check and listen routes.

The app drives the whole assessment with taps plus "listen now": POST /sessions/{id}/mic-check
and /listen call the speech worker, and what it hears is converted (ASM-8) and stored through
the usual submit logic. Most tests script the worker in process (simulate_session.ScriptedWorker,
answering in the worker's own shape); one runs a whole session against the real worker server
(app/speech/worker.py) in fake mode, over HTTP.
"""
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import get_config
from app.db.session import get_db
from app.main import create_app
from app.speech import worker
from app.speech.client import AsrClient, AsrMicBusy, AsrUnavailable, get_speech_client
from tests.reading_helpers import free_port
from tests.test_api_sessions import _client, _item_rows, _new_child, _rows, sim


@pytest.fixture
def seeded(db_engine):
    from app.seed.loader import load_seed
    from app.seed.validate import load_seed_data

    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def api(seeded):
    with _client(seeded) as client:
        yield client


@pytest.fixture
def child(seeded):
    return _new_child(seeded)


def _start(api, child) -> int:
    got = api.post("/sessions", json={"child_id": child})
    assert got.status_code == 201, got.text
    return got.json()["session_id"]


def _at(api, child, task_code: str, answered: int) -> tuple[int, dict]:
    """A session whose served item is the first `task_code` item, after `answered` answers."""
    out = sim.run_session(api, child, sim.SCENARIOS["independent_good"], stop_after=answered)
    step = out["steps"][-1]
    assert step["item"]["task_code"] == task_code, step
    return out["session_id"], step["item"]


def _listen(api, sid: int, item: dict, *heard) -> dict:
    api.speech.queue.extend(heard)
    got = api.post(f"/sessions/{sid}/listen",
                   json={"item_id": item["item_id"], "target": item["target"]})
    assert got.status_code == 200, got.text
    return got.json()


def _rows_for(seeded, sid: int, item: dict) -> list[dict]:
    key = {"passage": "passage_id", "question": "question_id"}.get(item["target"], "item_id")
    return [r for r in _item_rows(seeded, sid) if r[key] == item["item_id"]]


# --- acceptance: heard, move closer, silence ------------------------------------------------------


def test_heard_is_stored(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)  # after the mic check (the practice word comes before 1D)
    reply = _listen(api, sid, item, "c")
    assert reply["status"] == "stored" and reply["duplicate"] is False
    assert reply["next"]["item"]["task_code"] == "1C"  # the second letter-sound item
    (row,) = _rows_for(seeded, sid, item)
    assert (row["id"], row["correct"]) == (reply["response_id"], True)
    assert "analysis=assessment-converter/1" in row["asr_json"]["pipeline_version"]
    # The worker was asked for the letter-sound scorer, with the letters to listen for.
    call = api.speech.calls[-1]
    assert call[:2] == ("listen_item", "administer_letter_sound") and call[3] == item["item_id"]


def test_move_closer_then_heard_is_stored_once_and_correct(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    first = _listen(api, sid, item, "n")
    assert first == {"status": "move_closer", "response_id": None, "duplicate": False,
                     "next": None}
    assert _rows_for(seeded, sid, item) == []  # nothing stored
    # The served item is unchanged: the app listens again for the same item.
    assert api.get(f"/sessions/{sid}/next-item").json()["item"]["item_id"] == item["item_id"]
    second = _listen(api, sid, item, "c")
    assert second["status"] == "stored"
    (row,) = _rows_for(seeded, sid, item)
    assert row["correct"] is True and "reason" not in (row["events_json"] or {})


def test_move_closer_then_silence_is_stored_as_no_response(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    assert _listen(api, sid, item, "n")["status"] == "move_closer"
    reply = _listen(api, sid, item, "n")
    assert reply["status"] == "stored" and reply["next"]["item"]["item_id"] != item["item_id"]
    (row,) = _rows_for(seeded, sid, item)
    assert (row["correct"], row["events_json"]["reason"], row["asr_json"]) == (
        False, "no_response", None)


def test_move_closer_is_remembered_per_served_item(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    assert _listen(api, sid, item, "n")["status"] == "move_closer"
    session = _rows(seeded, "SELECT listen_state_json FROM assessment_sessions WHERE id = :s",
                    s=sid)[0]
    assert session["listen_state_json"] == {"move_closer": [f"item:{item['item_id']}:1"]}
    assert _listen(api, sid, item, "c")["status"] == "stored"
    # The next item starts afresh: its first silence asks to move closer again.
    nxt = api.get(f"/sessions/{sid}/next-item").json()["item"]
    assert _listen(api, sid, nxt, "n")["status"] == "move_closer"


def test_the_passage_is_read_once_through_listen(seeded, api, child):
    answered = 2 + 10 + 7  # mic check, practice, Stage 1, Stage 2 (5 ladder words, 2 nonwords)
    sid, item = _at(api, child, "S3", answered)
    reply = _listen(api, sid, item, sim.GOOD_READ)
    assert reply["status"] == "stored"
    (row,) = _rows_for(seeded, sid, item)
    assert (row["asr_json"]["words_correct"], row["asr_json"]["wpm"]) == (98, 90)
    assert [c[0] for c in api.speech.calls].count("listen_passage") == 1


def test_a_resend_after_it_was_stored_does_not_listen_again(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    first = _listen(api, sid, item, "c")
    calls = len(api.speech.calls)
    again = _listen(api, sid, item)  # nothing queued: the worker must not be asked
    assert again["duplicate"] is True and again["response_id"] == first["response_id"]
    assert len(api.speech.calls) == calls


def test_no_next_item_after_a_stored_answer_is_409_and_the_answer_is_kept(seeded, api, child,
                                                                            monkeypatch):
    from app.assessment import service

    sid, item = _at(api, child, "1C", 1)

    def exhausted(db, session_id):
        raise service.ContentExhausted("The content bank has no unused 1A item.", pool="1A")

    monkeypatch.setattr(service, "next_step", exhausted)
    api.speech.queue.append("c")
    got = api.post(f"/sessions/{sid}/listen",
                   json={"item_id": item["item_id"], "target": item["target"]})
    assert got.status_code == 409, got.text
    assert got.json()["detail"]["code"] == "content_exhausted"
    assert [r["status"] for r in _rows_for(seeded, sid, item)] == ["scored"]


# --- acceptance: Stage 1 waits for a passed mic check -------------------------------------------


def test_stage1_is_not_served_before_a_passed_mic_check(seeded, api, child):
    sid = _start(api, child)
    step = api.get(f"/sessions/{sid}/next-item").json()
    assert step["kind"] == "mic_check"
    # Too quiet: nothing stored, and the mic check is still the step.
    api.speech.queue.append("n")
    got = api.post(f"/sessions/{sid}/mic-check").json()
    assert got == {"status": "too_quiet", "next": None}
    assert _item_rows(seeded, sid) == []
    assert api.get(f"/sessions/{sid}/next-item").json()["kind"] == "mic_check"
    # Listening for any other item (the practice word, Stage 1) is refused until it passes.
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": step["item"]["item_id"] + 1,
                                                    "target": "item"})
    assert got.status_code == 409 and got.json()["detail"]["code"] == "item_not_served"
    # Passed: Stage 1 starts (with 1C; the practice word waits for 1D).
    api.speech.queue.append("c")
    passed = api.post(f"/sessions/{sid}/mic-check").json()
    assert passed["status"] == "passed" and passed["next"]["kind"] == "item"
    assert passed["next"]["item"]["task_code"] == "1C"
    (row,) = _item_rows(seeded, sid)
    assert row["correct"] is True and row["events_json"]["mic_check"] == "passed"


def test_the_mic_check_has_its_own_route(api, child):
    sid = _start(api, child)
    mic = api.get(f"/sessions/{sid}/next-item").json()["item"]
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": mic["item_id"], "target": "item"})
    assert got.status_code == 422 and got.json()["detail"]["code"] == "not_a_speech_item"


def test_a_mic_check_asked_again_after_it_passed_does_not_listen(api, child):
    sid = _start(api, child)
    api.speech.queue.append("c")
    assert api.post(f"/sessions/{sid}/mic-check").json()["status"] == "passed"
    calls = len(api.speech.calls)
    again = api.post(f"/sessions/{sid}/mic-check").json()
    assert again["status"] == "passed" and again["next"]["kind"] == "item"
    assert len(api.speech.calls) == calls


# --- tapped items stay on /responses ---------------------------------------------------------


def test_listen_refuses_a_tapped_item(seeded, api, child):
    sid, item = _at(api, child, "S5", 20)  # a question: the first tapped step
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": item["item_id"],
                                                    "target": item["target"]})
    assert got.status_code == 422 and got.json()["detail"]["code"] == "not_a_speech_item"
    assert _rows_for(seeded, sid, item) == []


def test_a_spoken_item_sent_to_responses_is_refused(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    got = api.post(f"/sessions/{sid}/responses",
                   json={"item_id": item["item_id"], "target": "item"})
    assert got.status_code == 422 and got.json()["detail"]["code"] == "not_a_speech_item"
    assert _rows_for(seeded, sid, item) == []


# --- acceptance: worker not running ---------------------------------------------------------------


def _app_with(engine, speech) -> TestClient:
    def test_db():
        with Session(engine, expire_on_commit=False) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_speech_client] = lambda: speech
    return TestClient(app)


@pytest.mark.parametrize("speech", [None, "dead"], ids=["not_configured", "not_running"])
def test_no_worker_is_503_and_nothing_is_stored(seeded, child, speech):
    if speech == "dead":
        speech = AsrClient(f"http://127.0.0.1:{free_port()}", timeout=2, listen_timeout=2)
    with _app_with(seeded, speech) as client:
        sid = client.post("/sessions", json={"child_id": child}).json()["session_id"]
        got = client.post(f"/sessions/{sid}/mic-check")
        assert got.status_code == 503 and got.json()["detail"]["code"] == "speech_unavailable"
        assert client.get(f"/sessions/{sid}/next-item").json()["kind"] == "mic_check"
        assert _item_rows(seeded, sid) == []
    # A listen with the worker down: test_a_worker_down_mid_session_stores_nothing_...


def test_a_worker_down_mid_session_stores_nothing_and_forgets_nothing(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    assert _listen(api, sid, item, "n")["status"] == "move_closer"
    api.speech.queue.append(AsrUnavailable("connection refused"))
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": item["item_id"],
                                                    "target": "item"})
    assert got.status_code == 503 and got.json()["detail"]["code"] == "speech_unavailable"
    assert _rows_for(seeded, sid, item) == []
    # The move-closer is still remembered: the next silence is stored as no_response.
    assert _listen(api, sid, item, "n")["status"] == "stored"


def test_a_busy_microphone_is_409(seeded, api, child):
    sid, item = _at(api, child, "1C", 1)
    api.speech.queue.append(AsrMicBusy("recording"))
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": item["item_id"],
                                                    "target": "item"})
    assert got.status_code == 409 and got.json()["detail"]["code"] == "microphone_busy"
    assert _rows_for(seeded, sid, item) == []


@pytest.mark.parametrize("raw", [{"heard": "yes"}, {"heard": True, "task_result": {}}],
                         ids=["not_an_answer", "no_models"])
def test_an_answer_the_converter_cannot_use_is_502(seeded, api, child, raw):
    sid, item = _at(api, child, "1C", 1)
    api.speech.queue.append({"raw": raw})
    got = api.post(f"/sessions/{sid}/listen", json={"item_id": item["item_id"],
                                                    "target": "item"})
    assert got.status_code == 502 and got.json()["detail"]["code"] == "analysis_rejected"
    assert _rows_for(seeded, sid, item) == []


# --- acceptance: whole sessions --------------------------------------------------------------


def test_scenarios_cover_every_level_and_both_comprehension_results():
    """test_api_sessions.test_full_session_reaches_each_result runs these through /listen."""
    levels = {sim.EXPECTED[s] for s in sim.SCENARIOS} - {None}
    assert levels == set(get_config()["reading_profiles"])
    assert {"independent_good", "independent_needs_support"} <= set(sim.SCENARIOS)


def test_a_session_with_move_closer_on_every_spoken_stage1_item(seeded, api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["move_closer"])
    assert out["result"]["decision"]["reading_profile"] == "developing_decoder"
    assert out["result"]["skill_profile"]["stage_outcomes"]["s1"]["score"] == 1.0


@pytest.fixture
def fake_worker_url():
    settings = worker.LiveMicSettings.from_config(get_config())
    listening, engine = worker.fake_listening(settings, [])
    server, w = worker.serve(free_port(), lambda: worker.fake_assess, listening=listening)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    w._ready.wait(5)
    yield f"http://127.0.0.1:{server.server_address[1]}", engine
    server.shutdown()
    server.server_close()


def test_a_whole_session_with_the_fake_worker_server(seeded, child, fake_worker_url):
    """The real worker (fake microphone and models) over HTTP, through the real client and
    converter: every spoken answer is right and the passage is read fluently."""
    url, engine = fake_worker_url
    with _app_with(seeded, AsrClient(url, timeout=10, listen_timeout=30)) as client:
        out = sim.run_session(client, child, sim.SCENARIOS["independent_good"])
    d = out["result"]["decision"]
    assert (d["reading_profile"], d["comprehension_status"]) == ("independent_reader", "good")
    calls = [c[0] for c in engine.calls]
    assert calls.count("administer_connected_text") == 1
    assert "administer_fluency" not in calls
    # 1C x3 + 1A x2 + 1B x2 + practice + 1D x3 + ladder 5 + nonwords 2 + passage
    assert len(calls) == 3 + 2 + 2 + 1 + 3 + 5 + 2 + 1
