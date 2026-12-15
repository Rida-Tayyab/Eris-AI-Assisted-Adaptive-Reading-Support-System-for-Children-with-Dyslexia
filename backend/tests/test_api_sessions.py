"""Integration tests for the assessment sessions API (D2-4), against the test database.

The content bank is loaded with the real seed loader. A scripted child
(scripts/simulate_session.py, reused on Day 5) drives the API end to end; see that file for the
script format.
"""
import copy
import importlib.util
import itertools
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import get_config
from app.db.session import get_db
from app.main import create_app
from app.seed.loader import load_seed
from app.seed.validate import load_seed_data
from app.speech.client import get_speech_client

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "simulate_session.py"
_spec = importlib.util.spec_from_file_location("simulate_session", _SCRIPT)
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)

# 1C shows its letters under prompt.grapheme on purpose (the sound said is the answer), so
# grapheme is checked on its own in test_no_item_payload_carries_an_answer.
ANSWER_FIELDS = {"answer", "accepted_variants", "correct_option", "expected", "expected_json",
                 "distractors", "confusion_pairs", "spoken_letter"}


@pytest.fixture
def seeded(db_engine: Engine) -> Engine:
    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def api(seeded: Engine) -> Iterator[TestClient]:
    with _client(seeded) as client:
        yield client


def _client(engine: Engine, speech=None) -> TestClient:
    """The app, with the speech worker scripted by the simulator (client.speech)."""
    def test_db() -> Iterator[Session]:
        with Session(engine, expire_on_commit=False) as db:
            yield db

    speech = speech if speech is not None else sim.ScriptedWorker()
    app = create_app()
    app.dependency_overrides[get_db] = test_db
    app.dependency_overrides[get_speech_client] = lambda: speech
    client = TestClient(app)
    client.speech = speech
    return client


def _rows(engine: Engine, sql: str, **params) -> list:
    with engine.connect() as conn:
        return list(conn.execute(text(sql), params).mappings())


_PARENTS = itertools.count(1)


def _new_child(engine: Engine, grade: int = 2) -> int:
    with engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES (:e, 'email') RETURNING id"
        ), {"e": f"parent{next(_PARENTS)}@example.com"}).scalar_one()
        return conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Child', '2019-01-15', :g) RETURNING id"
        ), {"p": parent, "g": grade}).scalar_one()


@pytest.fixture
def child(seeded: Engine) -> int:
    return _new_child(seeded)


# --- Full sessions to each result ----------------------------------------------------------------

RESULTS = [
    ("stage1_fail", "emerging_decoder", "not_assessed", 1),
    ("stage2_fail", "developing_decoder", "not_assessed", 2),
    ("stage3_fail", "developing_reader", "not_assessed", 3),
    ("stage4_fail", "growing_fluency", "not_assessed", 4),
    ("independent_good", "independent_reader", "good", None),
    ("independent_needs_support", "independent_reader", "needs_support", None),
]


@pytest.mark.parametrize(("scenario", "profile", "comprehension", "failed_stage"), RESULTS)
def test_full_session_reaches_each_result(api, child, scenario, profile, comprehension,
                                          failed_stage):
    out = sim.run_session(api, child, sim.SCENARIOS[scenario])
    result = out["result"]
    d = result["decision"]
    assert result["status"] == "finished"
    assert (d["reading_profile"], d["comprehension_status"], d["failed_stage"]) == (
        profile, comprehension, failed_stage
    )
    assert result["learner_profile"]["reading_profile"] == profile
    assert result["learner_profile_updated"] is True
    assert result["skill_profile"]["session_id"] == str(out["session_id"])
    # The practice word (a 1D word) comes just before the first 1D item (config 1.15.0).
    kinds = [s["kind"] if s["kind"] != "item" else s["item"]["task_code"] for s in out["steps"]]
    assert kinds[:2] == ["mic_check", "1C"]
    if "1D" in kinds:
        assert kinds[kinds.index("practice") + 1] == "1D" and kinds.count("practice") == 1
    # The same through GET /result.
    again = api.get(f"/sessions/{out['session_id']}/result").json()
    assert again == result


def test_stage_transitions_are_announced(api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["independent_good"])
    transitions = [s["item"]["stage_no"] for s in out["steps"] if s["kind"] == "stage_transition"]
    assert transitions == [2, 3, 5]  # Stage 4 serves nothing: it is computed from the passage


def test_progress_counts_items_in_the_stage(api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["stage1_fail"])
    stage1 = [s["progress"] for s in out["steps"] if s["kind"] == "item"]
    assert [p["item_number"] for p in stage1] == list(range(1, 11))
    assert {p["items_in_stage"] for p in stage1} == {10}


# --- Borderline at Stage 1 ---------------------------------------------------------------------


def test_a_borderline_stage1_takes_the_lower_level_without_extra_items(api, child):
    # 5 of 10 (50%) is inside the band around the 50% pass mark (config 1.14.0).
    out = sim.run_session(api, child, sim.SCENARIOS["borderline"])
    stage1_items = [s for s in out["steps"] if s["kind"] == "item" and s["item"]["stage_no"] == 1]
    assert len(stage1_items) == 10  # exactly the planned items, nothing extra
    s1 = out["result"]["skill_profile"]["stage_outcomes"]["s1"]
    assert (s1["outcome"], s1["score"], s1["extra_items_used"]) == ("fail", 0.5, False)
    d = out["result"]["decision"]
    assert (d["reading_profile"], d["borderline_decision"]) == ("emerging_decoder", True)
    assert out["result"]["learner_profile"]["borderline_decision"] is True


# The no-speech scenarios stop the session (a technical stop); they have their own tests below.
TECHNICAL_STOPS = {"no_response", "silent_reading"}


@pytest.mark.parametrize(
    "scenario", [s for s in sim.SCENARIOS if s != "borderline" and s not in TECHNICAL_STOPS]
)
def test_every_stage_serves_exactly_its_planned_items(seeded, api, child, scenario):
    out = sim.run_session(api, child, sim.SCENARIOS[scenario])
    served = [s["item"] for s in out["steps"] if s["kind"] in ("item", "stage_transition")]
    per_stage = {n: sum(1 for i in served if i["stage_no"] == n) for n in range(1, 6)}
    d = out["result"]["decision"]
    assert per_stage[1] == 10
    if d["stage_reached"] >= 3:
        # Config 1.15.0: 1 + 1 + 1 + 2 ladder words and 2 nonwords.
        assert (per_stage[2], per_stage[3]) == (7, 1)
    if d["stage_reached"] == 5:
        assert per_stage[5] == 4
    assert d["assessment_outcome"] in ("completed", "stopped_at_gate")


# --- The assessment runs once per child (ASM-10) -------------------------------------------------


def _profile_row(seeded, child: int) -> list[dict]:
    return _rows(seeded, "SELECT * FROM learner_profiles WHERE child_id = :c", c=child)


def test_a_finished_assessment_cannot_be_started_again(seeded, api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["stage4_fail"])
    before = _profile_row(seeded, child)

    again = api.post("/sessions", json={"child_id": child})

    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "assessment_done"
    assert again.json()["detail"]["session_id"] == out["session_id"]
    # Nothing was opened and the placement stands.
    sessions = _rows(seeded, "SELECT id FROM assessment_sessions WHERE child_id = :c", c=child)
    assert [s["id"] for s in sessions] == [out["session_id"]]
    assert _profile_row(seeded, child) == before


@pytest.mark.parametrize("scenario", ["stage1_fail", "independent_good"])
def test_the_learner_profile_is_written_once(seeded, api, child, scenario):
    out = sim.run_session(api, child, sim.SCENARIOS[scenario])
    profile = out["result"]["learner_profile"]
    assert profile["assessments_completed"] == 1
    assert profile["previous_reading_profile"] is None
    assert profile["reading_profile_since"] == profile["last_assessed_at"]
    rows = _profile_row(seeded, child)
    assert len(rows) == 1 and rows[0]["last_session_id"] == out["session_id"]
    assert rows[0]["profile_json"] == profile


def test_an_assessment_that_placed_nobody_lets_a_new_one_start(seeded, api, child):
    """No speech at all (a microphone problem) places nobody: the child can be assessed again,
    and reading sessions still wait for that assessment. The two answers never disagree."""
    sim.run_session(api, child, sim.SCENARIOS["no_response"])
    reading = api.post("/reading-sessions", json={"child_id": child})
    assert reading.status_code == 409
    assert reading.json()["detail"]["code"] == "assessment_required"

    out = sim.run_session(api, child, sim.SCENARIOS["stage3_fail"])

    assert out["result"]["learner_profile"]["assessments_completed"] == 1
    assert api.post("/sessions", json={"child_id": child}).json()["detail"]["code"] == (
        "assessment_done"
    )
    assert api.post("/reading-sessions", json={"child_id": child}).status_code == 201


def test_a_session_stopped_halfway_is_resumed_not_started_again(seeded, child):
    script = sim.SCENARIOS["independent_needs_support"]
    with _client(seeded) as client:
        part = sim.run_session(client, child, script, stop_after=20)
        stopped_at = client.get(f"/sessions/{part['session_id']}/next-item").json()

    with _client(seeded) as client:  # the app is opened again: it starts, and is sent back
        again = client.post("/sessions", json={"child_id": child})
        assert again.status_code == 409
        assert again.json()["detail"] == {
            "code": "session_in_progress",
            "message": again.json()["detail"]["message"],
            "session_id": part["session_id"],
        }
        resumed = client.get(f"/sessions/{part['session_id']}/next-item").json()
        assert resumed == stopped_at and resumed["kind"] != "mic_check"
        rest = sim.run_session(client, child, part["remaining"], session_id=part["session_id"])

    with _client(seeded) as client:
        straight = sim.run_session(client, _new_child(seeded), script)
    assert rest["result"]["decision"] == straight["result"]["decision"]
    sessions = _rows(seeded, "SELECT id FROM assessment_sessions WHERE child_id = :c", c=child)
    assert [s["id"] for s in sessions] == [part["session_id"]]


def test_a_session_open_from_before_the_rule_does_not_replace_the_profile(seeded, api, child):
    """A session started before ASM-10, for a child another assessment has since placed, is
    closed without a decision and the learner profile stays as it was."""
    from tests.reading_helpers import SKILLS, add_assessment

    started = _start(api, child)
    add_assessment(seeded, child, SKILLS)  # placed by another assessment meanwhile
    before = _profile_row(seeded, child)

    finished = api.post(f"/sessions/{started['session_id']}/finish")

    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "stopped_early"
    assert finished.json()["learner_profile_updated"] is False
    assert _profile_row(seeded, child) == before


# --- Every answer is scored ---------------------------------------------------------------------


def _item_rows(seeded, session_id: int) -> list[dict]:
    return _rows(seeded, (
        "SELECT r.* FROM item_responses r JOIN stage_runs s ON s.id = r.stage_run_id "
        "WHERE s.session_id = :s ORDER BY r.id"
    ), s=session_id)


def test_no_response_is_scored_wrong_and_never_offered_again(seeded, api, child):
    # 1A and 1B are spoken: nothing heard (twice) on one item of each, so no response.
    script = {**sim.SCENARIOS["stage2_fail"], "1A": "nc", "1B": "nc"}
    out = sim.run_session(api, child, script)
    stored = [r["stored"] for r in out["responses"]]
    assert {r["status"] for r in stored} <= {"scored", "stored", "passed"}
    assert all("retry_needed" not in r for r in stored)
    served = [(r["step"]["item"]["target"], r["step"]["item"]["item_id"]) for r in out["responses"]]
    assert len(served) == len(set(served))  # nothing is served twice
    assert {r["step"]["item"]["attempt_no"] for r in out["responses"]} == {1}

    skills = out["result"]["skill_profile"]["skills"]
    for name in ("blending", "segmenting"):
        s = skills[name]
        assert (s["n_scorable"], s["n_unscorable"], s["score"]) == (2, 0, 0.5)
    assert out["result"]["skill_profile"]["stage_outcomes"]["s1"]["score"] == 0.8  # 8 of 10
    assert out["result"]["skill_profile"]["n_unscorable_total"] == 0

    rows = _item_rows(seeded, out["session_id"])
    assert {r["status"] for r in rows} == {"scored"}
    no_response = [r for r in rows if (r["events_json"] or {}).get("reason") == "no_response"]
    assert len(no_response) == 2
    assert all(r["correct"] is False for r in no_response)
    # Nothing was heard (twice) for the spoken one, and nothing tapped: neither has a word.
    assert [r["asr_json"] for r in no_response] == [None, None]


@pytest.mark.parametrize(
    ("answers", "counted"),
    [(["w@phonological_substitution", "c"], 1), (["n", "c"], 0)],
)
def test_error_events_are_counted_once_per_answer(api, child, answers, counted):
    script = {**sim.SCENARIOS["stage2_fail"], "1A": answers}
    out = sim.run_session(api, child, script)
    counts = out["result"]["error_profile"]["counts_json"]
    assert counts["phonological_substitution"]["count"] == counted


def test_no_response_to_ladder_words_fails_the_level(api, child):
    # Level 3 (one word, config 1.15.0): no response counts as wrong, so the level fails.
    script = {**sim.SCENARIOS["stage2_fail"], "2C": "n"}
    result = sim.run_session(api, child, script)["result"]
    d = result["decision"]
    assert (d["reading_profile"], d["decoding_level"], d["failed_stage"]) == (
        "developing_decoder", 2, 2
    )
    level3 = result["skill_profile"]["skills"]["sight_word"]["by_level"]["L3"]
    assert level3 == {"correct": 0, "attempted": 1, "passed": False}
    assert result["learner_profile_updated"] is True


# --- No speech at all: a microphone problem, not a placement -------------------------------------


def _assert_placed_nobody(seeded, result: dict, child: int, stop_reason: str) -> None:
    d = result["decision"]
    assert result["status"] == "finished"
    assert (d["assessment_outcome"], d["reading_profile"], d["stop_reason"]) == (
        "insufficient_data", None, stop_reason
    )
    assert result["learner_profile_updated"] is False
    assert _rows(seeded, "SELECT * FROM learner_profiles WHERE child_id = :c", c=child) == []


def test_a_quiet_mic_check_is_asked_again_and_stage1_waits_for_a_passed_one(seeded, api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["quiet_mic_then_ok"])
    kinds = [s["kind"] for s in out["steps"]]
    # Stage 1 starts (1C) only after the passed mic check; the practice word waits for 1D.
    assert kinds[:4] == ["mic_check", "mic_check", "mic_check", "item"]
    assert out["steps"][3]["item"]["task_code"] == "1C"
    assert [r["stored"]["status"] for r in out["responses"][:3]] == [
        "too_quiet", "too_quiet", "passed"]
    assert out["result"]["decision"]["reading_profile"] == "emerging_decoder"
    # Only the passed mic check is stored.
    mic = [r for r in _item_rows(seeded, out["session_id"])
           if (r["events_json"] or {}).get("mic_check")]
    assert len(mic) == 1 and mic[0]["correct"] is True


def test_no_speech_in_all_of_stage1_places_nobody(seeded, api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["no_response"])
    _assert_placed_nobody(seeded, out["result"], child, "no_speech")
    assert out["result"]["skill_profile"]["stage_outcomes"]["s1"]["outcome"] == "insufficient_data"


# --- Guessing ------------------------------------------------------------------------------------


def test_trying_several_words_records_a_guessing_event(seeded, api, child):
    # Both 1D answers land on the right word after two wrong tries: correct, but guessing.
    script = {**sim.SCENARIOS["stage1_fail"], "1D": "gww"}
    out = sim.run_session(api, child, script)
    rows = [r for r in _item_rows(seeded, out["session_id"])
            if (r["events_json"] or {}).get("error_events")]
    assert len(rows) == 1 and rows[0]["correct"] is True
    event = rows[0]["events_json"]["error_events"][0]
    # Nemotron gives no word confidence: the event takes the "candidate" confidence (ASM-8).
    candidate = get_config()["error_signals"]["reliability_confidence"]["candidate"]
    assert (event["error_type"], event["recognized"], event["confidence"]) == (
        "whole_word_guessing", "qqq zzz", candidate
    )
    counts = out["result"]["error_profile"]["counts_json"]
    assert counts["whole_word_guessing"]["count"] == 1


# --- Errors and idempotency --------------------------------------------------------------------


def _start(api, child) -> dict:
    started = api.post("/sessions", json={"child_id": child})
    assert started.status_code == 201, started.text
    return started.json()


def _pass_mic(api, sid: int) -> dict:
    api.speech.queue.append("c")
    got = api.post(f"/sessions/{sid}/mic-check")
    assert got.status_code == 200 and got.json()["status"] == "passed", got.text
    return got.json()


# Answers before the first question: mic check, practice, Stage 1 (10), Stage 2 (5 ladder words
# and 2 nonwords, config 1.15.0), passage.
ANSWERS_BEFORE_QUESTIONS = 20


def _first_tap(api, child) -> tuple[int, dict]:
    """A session at its first tapped step: the first Stage 5 question (Stage 1 has no tapped
    task since 1E was removed)."""
    out = sim.run_session(api, child, sim.SCENARIOS["independent_good"],
                          stop_after=ANSWERS_BEFORE_QUESTIONS)
    step = out["steps"][-1]
    assert (step["item"]["task_code"], step["item"]["target"]) == ("S5", "question"), step
    return out["session_id"], step["item"]


def _tap(item: dict, option: str | None = None) -> dict:
    option = option if option is not None else item["options"][0]["id"]
    return {"item_id": item["item_id"], "target": item["target"], "attempt_no": 1,
            "chosen_option": option}


def test_start_returns_the_mic_check_first(api, child):
    started = _start(api, child)
    assert started["status"] == "in_progress"
    assert started["step"]["kind"] == "mic_check"
    assert started["step"]["item"]["task_code"] == "MIC"
    assert started["config_version"]


def test_next_item_is_repeatable(api, child):
    sid = _start(api, child)["session_id"]
    assert api.get(f"/sessions/{sid}/next-item").json() == api.get(
        f"/sessions/{sid}/next-item"
    ).json()


def test_duplicate_submit_is_idempotent(seeded, api, child):
    sid, item = _first_tap(api, child)
    before = len(_rows(seeded, "SELECT id FROM item_responses"))
    body = _tap(item)
    first = api.post(f"/sessions/{sid}/responses", json=body)
    second = api.post(f"/sessions/{sid}/responses", json=body)
    assert first.status_code == second.status_code == 200
    assert first.json()["duplicate"] is False and second.json()["duplicate"] is True
    assert first.json()["response_id"] == second.json()["response_id"]
    assert len(_rows(seeded, "SELECT id FROM item_responses")) == before + 1


def test_response_for_an_item_that_was_not_served_is_409(api, child):
    sid = _start(api, child)["session_id"]
    got = api.post(f"/sessions/{sid}/responses", json={"item_id": 999999, "target": "item",
                                                      "chosen_option": "a"})
    assert got.status_code == 409
    assert got.json()["detail"]["code"] == "item_not_served"


def test_unknown_session_is_404(api):
    assert api.get("/sessions/999999/next-item").status_code == 404
    assert api.post("/sessions/999999/finish").status_code == 404
    assert api.get("/sessions/999999/result").status_code == 404


def test_unknown_child_is_404(api):
    assert api.post("/sessions", json={"child_id": 999999}).status_code == 404


def test_invalid_bodies_are_422(api, child):
    started = _start(api, child)
    sid = started["session_id"]
    assert api.post("/sessions", json={"child": 1}).status_code == 422
    # Any answer sent for a spoken step (here the mic check) is refused: the server listens.
    tap = {"item_id": started["step"]["item"]["item_id"], "target": "item",
           "chosen_option": "hello"}
    got = api.post(f"/sessions/{sid}/responses", json=tap)
    assert got.status_code == 422 and got.json()["detail"]["code"] == "not_a_speech_item"


@pytest.mark.parametrize("field", ["speech_result", "passage_result"])
def test_responses_refuse_speech_and_passage_results_from_clients(seeded, api, child, field):
    sid, item = _first_tap(api, child)
    before = len(_rows(seeded, "SELECT id FROM item_responses"))
    got = api.post(f"/sessions/{sid}/responses", json={**_tap(item), field: {}})
    assert got.status_code == 422 and "listen" in got.text
    assert len(_rows(seeded, "SELECT id FROM item_responses")) == before


def test_a_finished_session_takes_no_more_responses(api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["stage1_fail"])
    sid = out["session_id"]
    got = api.post(f"/sessions/{sid}/responses", json={"item_id": 999999, "target": "item",
                                                      "chosen_option": "a"})
    assert got.status_code == 409 and got.json()["detail"]["code"] == "session_finished"
    assert api.post(f"/sessions/{sid}/finish").status_code == 409
    # A resend of a stored answer is still answered from the stored row.
    last = out["responses"][-1]
    again = api.post(f"/sessions/{sid}/responses", json=last["body"])
    assert again.status_code == 200 and again.json()["duplicate"] is True
    assert api.get(f"/sessions/{sid}/next-item").json()["kind"] == "finished"


def test_result_of_a_session_in_progress_is_409(api, child):
    sid = _start(api, child)["session_id"]
    got = api.get(f"/sessions/{sid}/result")
    assert got.status_code == 409 and got.json()["detail"]["code"] == "session_not_finished"


def test_finishing_early_stores_no_profiles(seeded, api, child):
    started = _start(api, child)
    sid = started["session_id"]
    _pass_mic(api, sid)
    result = api.post(f"/sessions/{sid}/finish").json()
    assert result["status"] == "stopped_early"
    assert result["decision"] is None and result["skill_profile"] is None
    assert result["learner_profile"] is None and result["learner_profile_updated"] is False
    assert _rows(seeded, "SELECT id FROM skill_profile_snapshots") == []


def test_an_unanswered_question_counts_as_wrong(api, child):
    # 2 right, 1 wrong, 1 not answered: 2 of 4 is below stage5.good_min_correct.
    out = sim.run_session(api, child, {**sim.SCENARIOS["independent_good"], "S5": "ccwn"})
    result = out["result"]
    assert result["status"] == "finished"
    d = result["decision"]
    assert (d["reading_profile"], d["comprehension_status"]) == (
        "independent_reader", "needs_support"
    )
    s5 = result["skill_profile"]["stage_outcomes"]["s5"]
    assert (s5["outcome"], s5["score"]) == ("fail", 0.5)


@pytest.mark.parametrize(
    ("reading", "asr_stored"),
    [("n", False), (sim.passage(0, 0, 0), True)],
    ids=["no_passage_result", "words_total_0"],
)
def test_a_silent_reading_gives_the_same_result_however_it_is_sent(seeded, api, child, reading,
                                                                   asr_stored):
    """No speech in the only Stage 3 passage: a microphone problem, so nobody is placed."""
    out = sim.run_session(api, child, {**sim.SCENARIOS["independent_good"], "S3": [reading]})
    result = out["result"]
    _assert_placed_nobody(seeded, result, child, "no_speech")
    s3 = result["skill_profile"]["stage_outcomes"]["s3"]
    assert (s3["outcome"], s3["score"]) == ("insufficient_data", None)
    # Silence says nothing about reading: no connected-text score is stored.
    assert result["skill_profile"]["skills"]["connected_text"] is None
    # One passage only: nothing replaces it.
    assert sum(1 for st in out["steps"] if st["item"] and st["item"]["target"] == "passage") == 1
    passage = next(r for r in _item_rows(seeded, out["session_id"]) if r["passage_id"])
    assert passage["status"] == "scored"
    assert passage["events_json"]["reason"] == "no_response"
    assert (passage["asr_json"] is not None) is asr_stored  # the pipeline ran only when it sent


def _patched_config(monkeypatch, **changes) -> dict:
    """Serve a changed copy of the config to the service (it reads it on every call)."""
    from app.assessment import service
    from app.config import get_config

    cfg = copy.deepcopy(get_config())
    for path, value in changes.items():
        *parents, last = path.split("__")
        node = cfg
        for key in parents:
            node = node[key]
        node[last] = value
    monkeypatch.setattr(service, "get_config", lambda: cfg)
    return cfg


def test_finish_closes_a_session_the_content_bank_cannot_continue(monkeypatch, seeded, api,
                                                                   child):
    # More words per ladder level than the content bank holds.
    _patched_config(monkeypatch, stage2__words_per_level=50)
    with pytest.raises(RuntimeError, match="content_exhausted"):
        sim.run_session(api, child, {**sim.SCENARIOS["independent_good"], "2A": "c" * 50})
    sid = _rows(seeded, "SELECT id FROM assessment_sessions WHERE child_id = :c", c=child)[0]["id"]
    finished = api.post(f"/sessions/{sid}/finish")
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "stopped_early"
    assert finished.json()["learner_profile"] is None
    # The child is free to start again.
    assert api.post("/sessions", json={"child_id": child}).status_code == 201


def test_finish_closes_a_session_whose_rules_changed(monkeypatch, seeded, api, child):
    started = _start(api, child)
    sid = started["session_id"]
    _pass_mic(api, sid)
    _patched_config(monkeypatch, config_version="9.9.9")
    got = api.get(f"/sessions/{sid}/next-item")
    assert got.status_code == 409 and got.json()["detail"]["code"] == "config_changed"
    finished = api.post(f"/sessions/{sid}/finish")
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "stopped_early"
    assert finished.json()["learner_profile"] is None  # nobody placed
    assert finished.json()["learner_profile_updated"] is False


# --- One assessment in progress per child ------------------------------------------------------


def test_a_child_has_one_assessment_in_progress_at_a_time(api, child):
    first = _start(api, child)
    again = api.post("/sessions", json={"child_id": child})
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "session_in_progress"
    assert again.json()["detail"]["session_id"] == first["session_id"]
    # Finishing the open one (here: early) lets a new one start.
    assert api.post(f"/sessions/{first['session_id']}/finish").json()["status"] == "stopped_early"
    assert api.post("/sessions", json={"child_id": child}).status_code == 201


# --- Restart ------------------------------------------------------------------------------------


def test_a_restart_mid_session_continues_to_the_same_result(seeded, child):
    script = sim.SCENARIOS["independent_needs_support"]
    with _client(seeded) as before_restart:
        part = sim.run_session(before_restart, child, script, stop_after=20)
    assert "result" not in part
    with _client(seeded) as after_restart:  # a new app: nothing kept in memory
        rest = sim.run_session(
            after_restart, child, part["remaining"], session_id=part["session_id"]
        )
    other = _new_child(seeded)
    with _client(seeded) as client:
        straight = sim.run_session(client, other, script)
    assert rest["result"]["decision"] == straight["result"]["decision"]
    assert rest["result"]["skill_profile"]["skills"] == straight["result"]["skill_profile"][
        "skills"
    ]
    assert len(part["responses"]) + len(rest["responses"]) == len(straight["responses"])


# --- Stored rows -------------------------------------------------------------------------------


def test_stored_rows_for_a_finished_session(seeded, api, child):
    out = sim.run_session(api, child, sim.SCENARIOS["independent_good"])
    sid = out["session_id"]

    session = _rows(seeded, "SELECT * FROM assessment_sessions WHERE id = :s", s=sid)[0]
    assert session["status"] == "finished" and session["ended_at"] is not None
    assert session["final_reading_profile"] == "independent_reader"
    assert (session["comprehension_status"], session["decoding_level"]) == ("good", 4)
    assert session["decision_json"]["assessment_outcome"] == "completed"

    runs = _rows(seeded, "SELECT * FROM stage_runs WHERE session_id = :s ORDER BY id", s=sid)
    assert [(r["stage_no"], r["outcome"]) for r in runs] == [
        (1, "pass"), (2, "pass"), (3, "pass"), (4, "pass"), (5, "pass")
    ]
    assert all(r["ended_at"] is not None for r in runs)
    assert [r["duration_ms"] is None for r in runs] == [False, False, False, True, False]
    assert runs[0]["score_json"]["score"] == 1.0
    assert runs[3]["score_json"]["detail"]["wpm_ratio"] > 1

    responses = _rows(seeded, (
        "SELECT r.* FROM item_responses r JOIN stage_runs s ON s.id = r.stage_run_id "
        "WHERE s.session_id = :s"
    ), s=sid)
    # mic check + practice + 10 Stage 1 + 5 ladder + 2 nonwords + 1 passage + 4 questions
    assert len(responses) == 24
    assert sum(r["passage_id"] is not None for r in responses) == 1
    assert sum(r["question_id"] is not None for r in responses) == 4
    passage = next(r for r in responses if r["passage_id"] is not None)
    assert passage["asr_json"]["words_correct"] == 98

    skill = _rows(seeded, "SELECT * FROM skill_profile_snapshots WHERE session_id = :s", s=sid)
    assert len(skill) == 1
    assert skill[0]["scores_json"] == skill[0]["snapshot_json"]["skills"]
    # 5 ladder words (config 1.15.0) are fewer than high confidence needs.
    assert skill[0]["confidence_json"]["sight_word"] == "medium"
    error = _rows(seeded, "SELECT * FROM error_profile_snapshots WHERE session_id = :s", s=sid)
    assert len(error) == 1 and error[0]["evidence_level"] == error[0]["snapshot_json"][
        "evidence_level"
    ]
    learner = _rows(seeded, "SELECT * FROM learner_profiles WHERE child_id = :c", c=child)
    assert len(learner) == 1
    assert learner[0]["reading_profile"] == "independent_reader"
    assert learner[0]["last_session_id"] == sid
    assert learner[0]["profile_json"]["skill_profile_snapshot_id"] == str(skill[0]["id"])
    assert learner[0]["profile_json"]["error_profile_snapshot_id"] == str(error[0]["id"])


def test_a_finished_assessment_lets_reading_sessions_start(api, child):
    assert api.post("/reading-sessions", json={"child_id": child}).status_code == 409
    sim.run_session(api, child, sim.SCENARIOS["stage4_fail"])
    assert api.post("/reading-sessions", json={"child_id": child}).status_code == 201


def test_reading_sessions_are_seeded_from_the_assessment(seeded, api, child):
    from app.interventions.persistence import load_learner

    placed = sim.run_session(api, child, {**sim.SCENARIOS["stage2_fail"], "1A": "cn"})
    assert api.post("/reading-sessions", json={"child_id": child}).status_code == 201
    with Session(seeded) as db:
        state, _ = load_learner(db, child)
    skills = placed["result"]["skill_profile"]["skills"]
    assert state["skill_profile"]["blending"] == skills["blending"]["score"] == 0.5
    assert state["skill_profile"]["sight_word"] == skills["sight_word"]["score"]


# --- No answers sent to the client ---------------------------------------------------------------


def _keys(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_no_item_payload_carries_an_answer(seeded, api):
    key = sim.AnswerKey()
    for scenario in ("independent_good", "stage1_fail"):
        # A child is assessed once (ASM-10): each run is a different child.
        out = sim.run_session(api, _new_child(seeded), sim.SCENARIOS[scenario])
        for step in out["steps"]:
            item = step.get("item")
            if not item:
                continue
            assert not _keys(item) & ANSWER_FIELDS, item
            if "grapheme" in item["prompt"]:
                # Only 1C shows letters, and plays nothing: its sound is the answer.
                assert item["task_code"] == "1C" and "audio" not in item["prompt"], item
            if item["response_type"] in ("tap", "choice") and item["task_code"] != "S5":
                # What is shown never holds the answer (spoken cues under "audio" are played).
                answer = str(key.item(item)["expected_json"]["answer"])
                shown = {str(v) for k, v in item["prompt"].items() if k != "audio"}
                assert answer not in shown, item
                assert set(item["prompt"].get("audio", {})) <= {"tts_text"}
            if item["task_code"] == "S5":
                assert "correct_option" not in json.dumps(item)


def test_openapi_lists_every_endpoint_without_answer_fields(api):
    schema = api.get("/openapi.json").json()
    paths = schema["paths"]
    assert {"/sessions", "/sessions/{session_id}/next-item", "/sessions/{session_id}/responses",
            "/sessions/{session_id}/finish", "/sessions/{session_id}/result",
            "/sessions/{session_id}/mic-check", "/sessions/{session_id}/listen"} <= set(paths)
    item_schema = schema["components"]["schemas"]["ItemOut"]
    assert not set(item_schema["properties"]) & ANSWER_FIELDS
    for name in ("StepOut", "ResponseBody", "SessionResultOut", "LearnerProfile",
                 "SkillProfileSnapshot", "ErrorProfileSnapshot", "ListenBody", "ListenOut",
                 "MicCheckOut"):
        assert name in schema["components"]["schemas"]


def test_a_duplicate_must_match_the_kind_as_well_as_the_id(api, child):
    """Items, passages and questions have separate ids: an answer for question N is not a
    resend of the answer stored for item N."""
    out = sim.run_session(api, child, sim.SCENARIOS["independent_good"],
                          stop_after=ANSWERS_BEFORE_QUESTIONS)
    sid = out["session_id"]
    item = next(r["step"]["item"] for r in out["responses"]
                if r["step"]["item"]["task_code"] == "1A")  # answered; no question is yet
    stored = next(r["stored"] for r in out["responses"] if r["step"]["item"] is item)
    same_id_other_kind = {"item_id": item["item_id"], "target": "question", "attempt_no": 1,
                          "chosen_option": "a"}
    got = api.post(f"/sessions/{sid}/responses", json=same_id_other_kind)
    assert got.status_code == 409, got.text
    assert got.json()["detail"]["code"] == "item_not_served"
    # The real resend is still recognised.
    resend = {"item_id": item["item_id"], "target": "item", "attempt_no": 1}
    again = api.post(f"/sessions/{sid}/responses", json=resend).json()
    assert again["duplicate"] is True and again["response_id"] == stored["response_id"]


def test_target_is_required(api, child):
    sid, item = _first_tap(api, child)
    body = _tap(item)
    del body["target"]
    assert api.post(f"/sessions/{sid}/responses", json=body).status_code == 422


def test_a_question_sharing_an_items_id_does_not_change_its_target(seeded, api, child):
    """Items and questions number their ids apart. Give a question of the passage the child
    reads the same id as the 1C item it gets wrong: the wrong answer must keep the item's
    target (its letters)."""
    # The first 1C item comes straight after the mic check (the practice word comes before 1D).
    script = {**sim.SCENARIOS["independent_good"], "1C": "wcc"}  # 9 of 10: Stage 1 passes
    out = sim.run_session(api, child, script, stop_after=1, finish=False)
    first_1c = out["steps"][-1]["item"]
    assert first_1c["task_code"] == "1C"
    with seeded.begin() as conn:
        question = conn.execute(text(
            "SELECT q.id FROM comprehension_questions q JOIN passages p ON p.id = q.passage_id "
            "WHERE p.level = 4 AND p.active ORDER BY p.seed_key, q.seed_key LIMIT 1"
        )).scalar_one()
        if question != first_1c["item_id"]:  # swap ids (no question is answered yet)
            swap = "UPDATE comprehension_questions SET id = :new WHERE id = :old"
            conn.execute(text(swap), {"new": -1, "old": first_1c["item_id"]})
            conn.execute(text(swap), {"new": first_1c["item_id"], "old": question})
            conn.execute(text(swap), {"new": question, "old": -1})

    # The rest of the session, on to the level-4 passage and its questions.
    result = sim.run_session(api, child, out["remaining"], session_id=out["session_id"])["result"]
    assert result["skill_profile"]["skills"]["letter_sound"]["wrong_choices"] == [
        {"target": first_1c["prompt"]["grapheme"], "chosen": "not decoded"}
    ]
    assert result["decision"]["comprehension_status"] == "good"
