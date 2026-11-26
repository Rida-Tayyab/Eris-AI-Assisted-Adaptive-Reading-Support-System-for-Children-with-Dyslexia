"""SCRUM-132: POST /reading-sessions/{id}/close against the real Postgres test database.

Acceptance: after closing, a new session for the same child loads the learner state as it
stood at close, unchanged. Fixtures (api, db_engine, child_id) are in conftest.py.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import InterventionHistoryEntry, ReadingSession
from app.interventions.persistence import load_controller, load_learner
from tests.reading_helpers import SKILLS, add_assessment


def _err(error_type, reliability="medium"):
    return {"type": error_type, "word": "mat", "reliability": reliability}


def _start(api, child_id):
    response = api.post("/reading-sessions", json={"child_id": child_id})
    assert response.status_code == 201, response.text
    return response.json()


def _submit(api, session_id, segment_id, errors):
    response = api.post(f"/reading-sessions/{session_id}/segments",
                        json={"segment_id": segment_id, "candidate_errors": errors})
    assert response.status_code == 200, response.text
    return response.json()


def _close(api, session_id):
    return api.post(f"/reading-sessions/{session_id}/close")


def _stored(db_engine, child_id, session_id):
    with Session(db_engine) as db:
        state, matrix = load_learner(db, child_id)
        row = db.get(ReadingSession, session_id)
        records = [(r.error_type.value, r.intervention_id, r.outcome.value, r.reward)
                   for r in db.scalars(select(InterventionHistoryEntry)
                                       .order_by(InterventionHistoryEntry.position))]
        return {"state": state, "matrix": matrix, "status": row.status.value,
                "ended_at": row.ended_at, "snapshot": row.controller_state_json,
                "records": records}


def _session_with_history(api, db_engine, child_id) -> int:
    """seg-1 triggers a repetition intervention; seg-2 shows repetition again but only at low
    reliability (-> inconclusive); seg-3 triggers an omission intervention, still waiting for
    its recovery window when the session is closed."""
    add_assessment(db_engine, child_id, SKILLS)
    session_id = _start(api, child_id)["reading_session_id"]
    _submit(api, session_id, "seg-1", [_err("repetition")])
    _submit(api, session_id, "seg-2", [_err("repetition", reliability="low")])
    _submit(api, session_id, "seg-3", [_err("omission")])
    return session_id


# --- closing ------------------------------------------------------------------------------------


def test_close_ends_pending_interventions_without_scoring_them(api, db_engine, child_id):
    session_id = _session_with_history(api, db_engine, child_id)
    before = _stored(db_engine, child_id, session_id)
    assert [r[2] for r in before["records"]] == ["inconclusive", "pending"]

    response = _close(api, session_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "closed" and body["already_closed"] is False
    assert body["ended_at"] is not None
    assert (body["segments"], body["interventions_shown"]) == (3, 2)
    assert body["unresolved_counts"] == {"inconclusive": 1, "session_ended": 1}

    after = _stored(db_engine, child_id, session_id)
    assert after["status"] == "closed" and after["ended_at"] is not None
    assert [(r[2], r[3]) for r in after["records"]] == [("inconclusive", None),
                                                       ("session_ended", None)]
    assert after["matrix"] == before["matrix"]  # nothing scored, so no Q-value moved
    assert after["state"]["error_profile"] == before["state"]["error_profile"]
    assert after["snapshot"]["state"]["closed"] is True
    assert after["snapshot"]["state"]["pending"] == []


def test_closing_a_session_with_nothing_pending(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    session_id = _start(api, child_id)["reading_session_id"]
    body = _close(api, session_id).json()
    assert body["already_closed"] is False
    assert (body["segments"], body["interventions_shown"]) == (0, 0)
    assert body["unresolved_counts"] == {"inconclusive": 0, "session_ended": 0}


def test_closing_again_changes_nothing_and_returns_the_same_summary(api, db_engine, child_id):
    session_id = _session_with_history(api, db_engine, child_id)
    first = _close(api, session_id).json()
    stored = _stored(db_engine, child_id, session_id)

    retry = _close(api, session_id)
    assert retry.status_code == 200, retry.text
    assert retry.json() == {**first, "already_closed": True}
    assert _stored(db_engine, child_id, session_id) == stored


def test_unknown_session_is_404(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    session_id = _start(api, child_id)["reading_session_id"]
    assert _close(api, session_id + 999).status_code == 404


def test_a_segment_after_close_is_refused(api, db_engine, child_id):
    session_id = _session_with_history(api, db_engine, child_id)
    _close(api, session_id)
    stored = _stored(db_engine, child_id, session_id)
    response = api.post(f"/reading-sessions/{session_id}/segments",
                        json={"segment_id": "seg-4", "candidate_errors": [_err("omission")]})
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "session_not_in_progress"
    assert _stored(db_engine, child_id, session_id) == stored


# --- acceptance: the next session continues from the state at close ----------------------------


def test_the_next_session_loads_the_learner_state_as_it_stood_at_close(
    api, db_engine, child_id,
):
    session_id = _session_with_history(api, db_engine, child_id)
    _close(api, session_id)
    at_close = _stored(db_engine, child_id, session_id)

    nxt = _start(api, child_id)
    assert nxt["learner_state_source"] == "saved"
    with Session(db_engine) as db:
        state, matrix = load_learner(db, child_id)
        controller = load_controller(db.get(ReadingSession, nxt["reading_session_id"]),
                                     state, matrix)
    assert state == at_close["state"]
    assert matrix == at_close["matrix"]
    assert controller.learner_state == at_close["state"]
    # A fresh controller for the new session: nothing carried over from the old one's window.
    assert controller.snapshot()["state"]["pending"] == []
    assert controller.snapshot()["state"]["closed"] is False
    assert controller.snapshot()["state"]["segments_seen"] == 0
