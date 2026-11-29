"""SCRUM-130: POST /reading-sessions against the real Postgres test database.

Fixtures (api, db_engine, child_id) and the skip/CI rule are in conftest.py; shared helpers
in reading_helpers.py.
"""
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.types import new_learner_state
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_config
from app.db.models import ReadingSession
from app.interventions.persistence import load_controller, load_learner, save_learner
from tests.reading_helpers import SKILLS, add_assessment, count_rows


def _start(api: TestClient, child: int):
    return api.post("/reading-sessions", json={"child_id": child})


# --- refusals ---------------------------------------------------------------------------------


def test_child_without_an_assessment_is_refused_and_nothing_is_written(api, db_engine, child_id):
    """Every real child is in this state today (nothing writes snapshots yet)."""
    response = _start(api, child_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "assessment_required"
    for table in ("reading_sessions", "learner_intervention_states", "effectiveness_cells"):
        assert count_rows(db_engine, table) == 0, table


def test_unknown_child_is_404(api, child_id):
    assert _start(api, child_id + 999).status_code == 404


def test_missing_child_id_is_422(api):
    assert api.post("/reading-sessions", json={}).status_code == 422


def test_second_session_while_one_is_in_progress_returns_its_id(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    first = _start(api, child_id).json()["reading_session_id"]

    response = _start(api, child_id)
    assert response.status_code == 409, response.text
    assert response.json()["detail"] == {
        "code": "session_in_progress",
        "message": "A reading session is already in progress for this child.",
        "reading_session_id": first,
    }
    assert count_rows(db_engine, "reading_sessions") == 1


# --- first session: seeded from the assessment ------------------------------------------------


def test_first_session_seeds_the_learner_from_the_assessment(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    response = _start(api, child_id)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["child_id"] == child_id
    assert body["status"] == "in_progress"
    assert body["config_version"] == get_config()["config_version"]
    assert body["learner_state_source"] == "assessment"

    with Session(db_engine) as db:
        state, matrix = load_learner(db, child_id)
        row = db.get(ReadingSession, body["reading_session_id"])
        controller = load_controller(row, state, matrix)
    assert state["skill_profile"] == {"blending": 1.0, "letter_sound": 0.667,
                                      "sight_word": 0.75, "nonword_decoding": 0.25}
    assert state["error_profile"] == new_learner_state()["error_profile"]
    assert state["intervention_history"] == []
    assert matrix == new_learner_matrix(build_shared_matrix())
    assert controller.snapshot()["state"]["pending"] == []
    assert controller.snapshot()["state"]["closed"] is False


def test_unreached_skills_keep_the_neutral_default(api, db_engine, child_id):
    add_assessment(db_engine, child_id, {"blending": {"score": 0.4}, "sight_word": None})
    assert _start(api, child_id).status_code == 201
    with Session(db_engine) as db:
        state, _ = load_learner(db, child_id)
    assert state["skill_profile"] == {"blending": 0.4, "letter_sound": 0.5,
                                      "sight_word": 0.5, "nonword_decoding": 0.5}


def test_the_most_recent_assessment_is_used(api, db_engine, child_id):
    add_assessment(db_engine, child_id, {"blending": {"score": 0.1}})
    add_assessment(db_engine, child_id, {"blending": {"score": 0.9}})
    assert _start(api, child_id).status_code == 201
    with Session(db_engine) as db:
        state, _ = load_learner(db, child_id)
    assert state["skill_profile"]["blending"] == 0.9


# --- later sessions: a personalised learner is never reset ------------------------------------


def test_personalised_learner_is_loaded_not_reseeded(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    # What the engine has learned about this child so far.
    state = new_learner_state()
    state["skill_profile"].update({"blending": 0.2, "sight_word": 0.95})
    state["error_profile"]["repetition"] = 4
    state["intervention_history"] = [
        {"error_type": "repetition", "intervention_id": "sentence_shortening",
         "reward": 1.0, "outcome": "resolved"},
    ]
    matrix = new_learner_matrix(build_shared_matrix())
    matrix["repetition"]["sentence_shortening"] = 0.91
    with Session(db_engine) as db, db.begin():
        save_learner(db, child_id, state, matrix)
    # A newer assessment must not overwrite it.
    add_assessment(db_engine, child_id, {"blending": {"score": 1.0}, "sight_word": {"score": 0.0}})

    response = _start(api, child_id)
    assert response.status_code == 201, response.text
    assert response.json()["learner_state_source"] == "saved"
    with Session(db_engine) as db:
        reloaded_state, reloaded_matrix = load_learner(db, child_id)
        row = db.get(ReadingSession, response.json()["reading_session_id"])
        controller = load_controller(row, reloaded_state, reloaded_matrix)
    assert reloaded_state == state
    assert reloaded_matrix == matrix
    assert controller.learner_state == state


def test_after_a_session_is_closed_the_next_one_continues_the_same_learner(
    api, db_engine, child_id,
):
    add_assessment(db_engine, child_id, SKILLS)
    first = _start(api, child_id).json()
    with db_engine.begin() as conn:  # closing is SCRUM-132; done directly here
        conn.execute(text("UPDATE reading_sessions SET status = 'closed' WHERE id = :i"),
                     {"i": first["reading_session_id"]})

    second = _start(api, child_id)
    assert second.status_code == 201, second.text
    assert second.json()["learner_state_source"] == "saved"
    assert second.json()["reading_session_id"] != first["reading_session_id"]
    assert count_rows(db_engine, "learner_intervention_states") == 1


def test_saved_learner_continues_without_an_assessment_pointer(api, db_engine, child_id):
    """A child already reading does not need the snapshot (e.g. no pointer after an upgrade)."""
    with Session(db_engine) as db, db.begin():
        save_learner(db, child_id, new_learner_state(), new_learner_matrix(build_shared_matrix()))
    response = _start(api, child_id)
    assert response.status_code == 201, response.text
    assert response.json()["learner_state_source"] == "saved"
