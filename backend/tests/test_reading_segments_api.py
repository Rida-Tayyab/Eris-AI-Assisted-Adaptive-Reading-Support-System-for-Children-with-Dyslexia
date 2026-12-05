"""SCRUM-131: POST /reading-sessions/{id}/segments against the real Postgres test database.

Acceptance: processing a segment updates the persisted state - checked by reloading from the
database, not from the response. Fixtures (api, db_engine, child_id) are in conftest.py.
"""
from typing import get_args

import pytest
from alembic import command
from eris_intervention.session_bridge import _RELIABILITY_RANK
from eris_intervention.types import DEFAULT_ERROR_TYPES
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.reading_sessions import ACCEPTED_ERROR_TYPES, Reliability
from app.db.models import InterventionHistoryEntry, ReadingSegment, ReadingSession
from app.interventions.persistence import load_learner
from tests.reading_helpers import SKILLS, add_assessment, count_rows
from tests.test_migrations import _alembic_config, _reset


def _err(error_type, word="mat", reliability="medium", **extra):
    return {"type": error_type, "word": word, "word_index": 3, "expected": word,
            "start": 1.0, "end": 1.4, "evidence": ["asr"], "reliability": reliability, **extra}


def _session(api, db_engine, child_id) -> int:
    add_assessment(db_engine, child_id, SKILLS)
    response = api.post("/reading-sessions", json={"child_id": child_id})
    assert response.status_code == 201, response.text
    return response.json()["reading_session_id"]


def _submit(api, session_id, segment_id, errors):
    return api.post(f"/reading-sessions/{session_id}/segments",
                    json={"segment_id": segment_id, "candidate_errors": errors})


def _stored(db_engine, child_id, session_id):
    """Everything the endpoint persisted, read back from the database."""
    with Session(db_engine) as db:
        state, matrix = load_learner(db, child_id)
        snapshot = db.get(ReadingSession, session_id).controller_state_json
        records = list(db.scalars(
            select(InterventionHistoryEntry).order_by(InterventionHistoryEntry.position)))
        segments = list(db.scalars(select(ReadingSegment).order_by(ReadingSegment.position)))
        return state, matrix, snapshot, records, segments


# --- vocabulary stays aligned with the engine (no database) -----------------------------------


def test_accepted_reliability_levels_are_the_controllers():
    assert set(get_args(Reliability)) == set(_RELIABILITY_RANK)


def test_accepted_types_are_the_six_plus_the_pipelines_extras():
    assert ACCEPTED_ERROR_TYPES == set(DEFAULT_ERROR_TYPES) | {
        "phonological_omission", "word_substitution", "insertion",
    }


# --- acceptance: the segment's effect is in the database --------------------------------------


def test_a_segment_with_an_error_triggers_an_intervention_and_is_persisted(
    api, db_engine, child_id,
):
    session_id = _session(api, db_engine, child_id)
    response = _submit(api, session_id, "seg-1", [_err("phonological_substitution")])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["position"] == 0 and body["replayed"] is False
    [shown] = body["interventions"]
    assert shown["error_type"] == "phonological_substitution"
    assert shown["word"] == "mat"
    assert shown["label"] and shown["modality"] and shown["delivery"]

    state, _, snapshot, records, segments = _stored(db_engine, child_id, session_id)
    assert state["error_profile"]["phonological_substitution"] == 1
    assert [(r.error_type.value, r.intervention_id, r.outcome.value, r.reading_session_id)
            for r in records] == [("phonological_substitution", shown["intervention_id"],
                                   "pending", session_id)]
    assert snapshot["state"]["segments_seen"] == 1
    assert snapshot["state"]["pending"] == [{
        "error_type": "phonological_substitution",
        "intervention_id": shown["intervention_id"], "segments_waited": 0,
    }]
    assert [(s.segment_id, s.position) for s in segments] == [("seg-1", 0)]
    assert segments[0].candidate_errors_json == [_err("phonological_substitution")]


def test_a_clean_next_segment_resolves_the_intervention_and_updates_the_matrix(
    api, db_engine, child_id,
):
    session_id = _session(api, db_engine, child_id)
    first = _submit(api, session_id, "seg-1", [_err("repetition")]).json()
    intervention_id = first["interventions"][0]["intervention_id"]
    _, matrix_before, _, _, _ = _stored(db_engine, child_id, session_id)

    clean = _submit(api, session_id, "seg-2", [])
    assert clean.status_code == 200, clean.text
    assert clean.json()["interventions"] == []

    _, matrix_after, snapshot, records, _ = _stored(db_engine, child_id, session_id)
    assert [(r.outcome.value, r.reward) for r in records] == [("resolved", 1.0)]
    q_before = matrix_before["repetition"][intervention_id]
    assert matrix_after["repetition"][intervention_id] > q_before
    assert snapshot["state"]["pending"] == []
    assert snapshot["state"]["segments_seen"] == 2


def test_the_controller_state_carries_over_between_requests(api, db_engine, child_id):
    """Each request restores the controller from the database: an error seen in segment 1
    and again in segment 2 resolves segment 1's intervention as recurred."""
    session_id = _session(api, db_engine, child_id)
    _submit(api, session_id, "seg-1", [_err("omission")])
    _submit(api, session_id, "seg-2", [_err("omission")])
    _, _, _, records, _ = _stored(db_engine, child_id, session_id)
    assert [(r.outcome.value, r.reward) for r in records] == [("resolved", 0.0),
                                                             ("pending", None)]


def test_real_pipeline_shapes_are_accepted(api, db_engine, child_id):
    """As eris/pipeline.py emits them: a repetition has `heard`/`after_word_index`, an
    omission from the phone model has `observed: null`, insertions are not error types."""
    session_id = _session(api, db_engine, child_id)
    errors = [
        {"type": "repetition", "heard": "the", "after_word_index": 2, "start": 0.5, "end": 0.7,
         "evidence": ["asr"], "reliability": "medium", "review_required": True,
         "note": "word repeated in transcript"},
        {"type": "phonological_omission", "word": "cat", "word_index": 1, "expected": "k",
         "observed": None, "start": 0.2, "end": 0.4, "evidence": ["pasketti"],
         "reliability": "low", "review_required": True},
        {"type": "insertion", "heard": "um", "after_word_index": 0, "start": 0.0, "end": 0.1,
         "evidence": ["asr"], "reliability": "medium", "review_required": True},
    ]
    response = _submit(api, session_id, "seg-1", errors)
    assert response.status_code == 200, response.text
    assert [i["error_type"] for i in response.json()["interventions"]] == ["repetition"]
    assert response.json()["interventions"][0]["word"] == "the"  # from `heard`
    _, _, _, _, segments = _stored(db_engine, child_id, session_id)
    assert segments[0].candidate_errors_json == errors  # stored exactly as sent


# --- retries: a segment is processed once ------------------------------------------------------


def test_a_retried_segment_is_answered_from_the_database_not_processed_twice(
    api, db_engine, child_id,
):
    session_id = _session(api, db_engine, child_id)
    first = _submit(api, session_id, "seg-1", [_err("repetition")])
    retry = _submit(api, session_id, "seg-1", [_err("repetition")])
    assert retry.status_code == 200, retry.text
    assert retry.json()["replayed"] is True
    assert retry.json()["interventions"] == first.json()["interventions"]

    state, _, snapshot, records, segments = _stored(db_engine, child_id, session_id)
    assert state["error_profile"]["repetition"] == 1
    assert len(records) == 1 and len(segments) == 1
    assert snapshot["state"]["segments_seen"] == 1


def test_same_segment_id_with_different_errors_is_a_conflict(api, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    _submit(api, session_id, "seg-1", [_err("repetition")])
    before = _stored(db_engine, child_id, session_id)
    response = _submit(api, session_id, "seg-1", [_err("omission")])
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "segment_conflict"
    after = _stored(db_engine, child_id, session_id)
    assert after[:3] == before[:3]
    assert len(after[3]) == len(before[3]) and len(after[4]) == len(before[4])


# --- refusals ---------------------------------------------------------------------------------


def test_unknown_session_is_404(api, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    assert _submit(api, session_id + 999, "seg-1", []).status_code == 404


def test_a_closed_session_takes_no_segments_and_nothing_changes(api, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    with db_engine.begin() as conn:  # closing is SCRUM-132; done directly here
        conn.execute(text("UPDATE reading_sessions SET status = 'closed' WHERE id = :i"),
                     {"i": session_id})
    before = _stored(db_engine, child_id, session_id)
    response = _submit(api, session_id, "seg-1", [_err("repetition")])
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "session_not_in_progress"
    assert _stored(db_engine, child_id, session_id)[:3] == before[:3]
    assert count_rows(db_engine, "reading_segments") == 0


@pytest.mark.parametrize("body", [
    {"segment_id": "s", "candidate_errors": [_err("guessing")]},                  # unknown type
    {"segment_id": "s", "candidate_errors": [_err("omission", reliability="0.9")]},  # numeric
    {"segment_id": "s", "candidate_errors": [{"type": "omission"}]},              # no reliability
    {"segment_id": "s", "candidate_errors": [_err("omission", word_index="three")]},
    {"segment_id": "", "candidate_errors": []},                                    # empty id
    {"candidate_errors": []},                                                      # no id
    {"segment_id": "s", "candidate_errors": "omission"},                           # not a list
])
def test_malformed_segments_are_422_and_nothing_changes(api, db_engine, child_id, body):
    session_id = _session(api, db_engine, child_id)
    before = _stored(db_engine, child_id, session_id)
    response = api.post(f"/reading-sessions/{session_id}/segments", json=body)
    assert response.status_code == 422, response.text
    assert _stored(db_engine, child_id, session_id)[:3] == before[:3]


# --- determinism (SCRUM-133 relies on it) -----------------------------------------------------

SCRIPT = [
    ("seg-1", [_err("phonological_substitution"), _err("repetition", word="the")]),
    ("seg-2", [_err("phonological_substitution")]),
    ("seg-3", [_err("repetition", word="the"), _err("omission", word="a")]),
    ("seg-4", []),
    ("seg-5", [_err("phonological_substitution", reliability="high")]),
    ("seg-6", [_err("omission", word="a"), _err("phonological_substitution")]),
    ("seg-7", [_err("repetition", word="the")]),
    ("seg-8", [_err("phonological_substitution"), _err("omission", word="a")]),
]


def _run_script(api, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    shown = [_submit(api, session_id, sid, errs).json()["interventions"] for sid, errs in SCRIPT]
    state, matrix, snapshot, _, _ = _stored(db_engine, child_id, session_id)
    return shown, state, matrix, snapshot


def test_the_same_script_on_a_fresh_database_gives_the_same_interventions(
    api, db_engine, child_id,
):
    first = _run_script(api, db_engine, child_id)
    # A fresh database: same ids, so the same per-segment seeds.
    _reset(db_engine)
    command.upgrade(_alembic_config(), "head")
    with db_engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email') "
            "RETURNING id")).scalar_one()
        again_child = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Test Child', '2018-01-01', 2) RETURNING id"), {"p": parent}).scalar_one()
    assert again_child == child_id
    second = _run_script(api, db_engine, child_id)
    assert second == first
    assert any(first[0]), "the script should trigger at least one intervention"


def test_a_fixed_policy_session_keeps_the_policy_and_never_updates_the_matrix(
    api, db_engine, child_id,
):
    """EVAL-1: the policy given at start holds across requests."""
    add_assessment(db_engine, child_id, SKILLS)
    started = api.post("/reading-sessions", json={"child_id": child_id, "policy": "fixed"})
    assert started.status_code == 201, started.text
    session_id = started.json()["reading_session_id"]
    _, matrix_before, _, _, _ = _stored(db_engine, child_id, session_id)

    first = _submit(api, session_id, "seg-1", [_err("repetition")]).json()
    assert first["interventions"][0]["intervention_id"] == "moving_word_highlight"
    _submit(api, session_id, "seg-2", [])

    _, matrix_after, snapshot, records, _ = _stored(db_engine, child_id, session_id)
    assert snapshot["settings"]["policy"] == "fixed"
    assert [(r.intervention_id, r.outcome.value, r.reward) for r in records] == [
        ("moving_word_highlight", "resolved", 1.0)]
    assert matrix_after == matrix_before


def test_an_unknown_policy_is_rejected(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    response = api.post("/reading-sessions", json={"child_id": child_id, "policy": "random"})
    assert response.status_code == 422, response.text
    assert count_rows(db_engine, "reading_sessions") == 0
