"""SCRUM-129 layer 2: eris_intervention state round-trips through the real Postgres tables.

Acceptance: a full LearnerState + effectiveness matrix + InterventionController
(pending + history) survives save-then-reload with no data loss - checked by replaying the
same later segments through the original and the reloaded controller with identical
randomness. Uses the same test database and skip rule as test_migrations.py (Postgres via
`docker compose up -d db`; skipped if unreachable - run `pytest -q -rs` to see skips - and
a failure instead when CI is set).

The two taxonomy tests at the top need no database and always run.
"""
import json
import os
import random
from collections.abc import Iterator

import pytest
from alembic import command
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.session_bridge import InterventionController
from eris_intervention.types import (
    DEFAULT_ERROR_TYPES,
    OUTCOME_INCONCLUSIVE,
    OUTCOME_PENDING,
    OUTCOME_RESOLVED,
    OUTCOME_SESSION_ENDED,
    new_learner_state,
)
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.enums import ErrorType, InterventionOutcome, ReadingSessionStatus
from app.db.models import InterventionHistoryEntry, ReadingSession
from app.interventions.persistence import (
    PersistenceConflict,
    create_reading_session,
    load_controller,
    load_learner,
    save_controller,
    save_learner,
)
from tests.test_migrations import TEST_DATABASE_URL, _alembic_config, _reset

# --- taxonomy alignment (no database) ---------------------------------------------------------


def test_backend_error_types_are_exactly_the_engines_six():
    assert [e.value for e in ErrorType] == list(DEFAULT_ERROR_TYPES)


def test_backend_outcomes_are_exactly_the_engines_outcomes():
    assert {o.value for o in InterventionOutcome} == {
        OUTCOME_PENDING, OUTCOME_RESOLVED, OUTCOME_INCONCLUSIVE, OUTCOME_SESSION_ENDED,
    }


# --- fixtures ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = make_url(TEST_DATABASE_URL)
    if "test" not in (url.database or ""):
        pytest.fail(f"Refusing to wipe database {url.database!r}: its name must contain 'test'.")
    eng = create_engine(url, poolclass=NullPool)
    try:
        with eng.connect():
            pass
    except OperationalError:
        eng.dispose()
        message = (
            "Postgres test database not reachable. Is `docker compose up -d db` running, "
            "and does the eris_test database exist?"
        )
        if os.environ.get("CI"):
            pytest.fail(message)  # same rule as test_migrations.py: never skip in CI
        pytest.skip(message)
    yield eng
    eng.dispose()


@pytest.fixture
def db_engine(engine: Engine) -> Iterator[Engine]:
    _reset(engine)
    command.upgrade(_alembic_config(), "head")
    yield engine
    _reset(engine)


@pytest.fixture
def child_id(db_engine: Engine) -> int:
    with db_engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email') "
            "RETURNING id"
        )).scalar_one()
        return conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Test Child', '2018-01-01', 2) RETURNING id"
        ), {"p": parent}).scalar_one()


# --- a populated session (same shape as tests/test_controller_snapshot.py) --------------------


def _err(error_type, reliability="medium"):
    return {"type": error_type, "word": "w", "reliability": reliability}


def _seg(sid, errors):
    return {"segment_id": sid, "candidate_errors": errors}


HISTORY_SEGMENTS = [
    _seg("s1", [_err("repetition"), _err("omission")]),
    _seg("s2", [_err("repetition")]),
    _seg("s3", [_err("omission", "low"), _err("visual_reversal", "candidate")]),
    _seg("s4", []),
    _seg("s5", [_err("phonological_substitution", "high")]),
    _seg("s6", []),
]
LATER_SEGMENTS = [
    _seg("s7", [_err("phonological_substitution"), _err("repetition")]),
    _seg("s8", [_err("omission", "high")]),
    _seg("s9", []),
    _seg("s10", [_err("repetition", "low")]),
    _seg("s11", [_err("whole_word_guessing", "candidate"), _err("omission")]),
]


def _populated() -> InterventionController:
    state = new_learner_state()
    state["skill_profile"].update({"letter_sound": 0.3, "blending": 0.7})
    controller = InterventionController(
        state, new_learner_matrix(build_shared_matrix()), epsilon=0.3,
        recovery_window_segments=3, rng=random.Random(0), max_interventions_per_segment=2,
        priority_weights={"skill_weakness": 0.5, "session_evidence": 0.3,
                          "reliability": 0.2, "severity": 0.0},
    )
    for seg in HISTORY_SEGMENTS:
        controller.on_segment_done(seg)
    return controller


def _save(db_engine: Engine, child_id: int, controller: InterventionController) -> int:
    with Session(db_engine) as db, db.begin():
        row = create_reading_session(db, child_id, controller, config_version="1.1.0")
        save_learner(db, child_id, controller.learner_state, controller.learner_matrix,
                     reading_session_id=row.id)
        return row.id


def _reload(db_engine: Engine, child_id: int, session_id: int, rng=None) -> InterventionController:
    with Session(db_engine) as db:
        loaded = load_learner(db, child_id)
        assert loaded is not None
        state, matrix = loaded
        return load_controller(db.get(ReadingSession, session_id), state, matrix, rng=rng)


# --- the acceptance test ----------------------------------------------------------------------


def test_full_state_round_trips_and_behaves_identically(db_engine, child_id):
    original = _populated()
    session_id = _save(db_engine, child_id, original)
    original.rng = random.Random(99)
    reloaded = _reload(db_engine, child_id, session_id, rng=random.Random(99))

    # No data loss: everything comes back exactly.
    assert reloaded.learner_state == original.learner_state
    assert reloaded.learner_matrix == original.learner_matrix
    assert reloaded.snapshot() == original.snapshot()

    # And it behaves identically from here on.
    for seg in LATER_SEGMENTS:
        assert reloaded.on_segment_done(seg) == original.on_segment_done(seg), seg["segment_id"]
        assert reloaded.learner_state == original.learner_state, seg["segment_id"]
        assert reloaded.learner_matrix == original.learner_matrix, seg["segment_id"]
    assert reloaded.close() == original.close()


def test_saving_again_appends_and_updates_then_reloads_exactly(db_engine, child_id):
    """The per-request path: save, keep going, save again (new records + changed outcomes
    and rewards on existing ones), reload."""
    controller = _populated()
    session_id = _save(db_engine, child_id, controller)
    for seg in LATER_SEGMENTS:
        controller.on_segment_done(seg)
    controller.close()
    with Session(db_engine) as db, db.begin():
        save_learner(db, child_id, controller.learner_state, controller.learner_matrix,
                     reading_session_id=session_id)
        save_controller(db, db.get(ReadingSession, session_id), controller)

    reloaded = _reload(db_engine, child_id, session_id)
    assert reloaded.learner_state == controller.learner_state
    assert reloaded.learner_matrix == controller.learner_matrix
    assert reloaded.snapshot() == controller.snapshot()
    outcomes = {r["outcome"] for r in reloaded.learner_state["intervention_history"]}
    assert outcomes == {OUTCOME_RESOLVED, OUTCOME_INCONCLUSIVE, OUTCOME_SESSION_ENDED}
    with pytest.raises(RuntimeError):  # closed sessions stay closed
        reloaded.on_segment_done(_seg("late", [_err("repetition")]))


def test_snapshot_is_stored_as_json_unchanged(db_engine, child_id):
    controller = _populated()
    session_id = _save(db_engine, child_id, controller)
    with Session(db_engine) as db:
        row = db.get(ReadingSession, session_id)
        assert row.controller_state_json == json.loads(json.dumps(controller.snapshot()))
        assert row.status is ReadingSessionStatus.IN_PROGRESS


def test_history_records_remember_their_session(db_engine, child_id):
    first = _populated()
    first_id = _save(db_engine, child_id, first)
    n_first = len(first.learner_state["intervention_history"])

    # A second session for the same child: a new controller on the same learner.
    second = InterventionController(first.learner_state, first.learner_matrix,
                                    max_interventions_per_segment=1,
                                    priority_weights=first.priority_weights)
    second.on_segment_done(LATER_SEGMENTS[0])
    with Session(db_engine) as db, db.begin():
        second_row = create_reading_session(db, child_id, second, config_version="1.1.0")
        save_learner(db, child_id, second.learner_state, second.learner_matrix,
                     reading_session_id=second_row.id)
        second_id = second_row.id

    with Session(db_engine) as db:
        sessions = [e.reading_session_id for e in db.scalars(
            select(InterventionHistoryEntry).order_by(InterventionHistoryEntry.position)
        )]
    assert sessions[:n_first] == [first_id] * n_first
    assert set(sessions[n_first:]) == {second_id}


def test_nothing_saved_loads_as_none(db_engine, child_id):
    with Session(db_engine) as db:
        assert load_learner(db, child_id) is None


# --- no silent data loss ----------------------------------------------------------------------


def test_saving_shorter_history_is_refused(db_engine, child_id):
    controller = _populated()
    _save(db_engine, child_id, controller)
    truncated = dict(controller.learner_state,
                     intervention_history=controller.learner_state["intervention_history"][:-1])
    with Session(db_engine) as db, db.begin(), pytest.raises(PersistenceConflict):
        save_learner(db, child_id, truncated, controller.learner_matrix)


def test_rewriting_a_stored_record_is_refused(db_engine, child_id):
    controller = _populated()
    _save(db_engine, child_id, controller)
    history = [dict(r) for r in controller.learner_state["intervention_history"]]
    history[0]["intervention_id"] = "something_else"
    with Session(db_engine) as db, db.begin(), pytest.raises(PersistenceConflict):
        save_learner(db, child_id, dict(controller.learner_state, intervention_history=history),
                     controller.learner_matrix)


def test_dropping_a_stored_matrix_cell_is_refused(db_engine, child_id):
    controller = _populated()
    _save(db_engine, child_id, controller)
    matrix = {et: dict(cells) for et, cells in controller.learner_matrix.items()}
    matrix["repetition"].pop("sentence_shortening")
    with Session(db_engine) as db, db.begin(), pytest.raises(PersistenceConflict):
        save_learner(db, child_id, controller.learner_state, matrix)


# --- the reward/outcome rule is enforced by the database itself ------------------------------


@pytest.mark.parametrize("outcome,reward", [
    ("resolved", None), ("pending", 1.0), ("inconclusive", 0.0), ("session_ended", 1.0),
])
def test_reward_set_exactly_when_resolved(db_engine, child_id, outcome, reward):
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO intervention_records "
            "(child_id, position, error_type, intervention_id, reward, outcome) "
            "VALUES (:c, 0, 'repetition', 'sentence_shortening', :r, :o)"
        ), {"c": child_id, "r": reward, "o": outcome})


def test_unknown_outcome_is_rejected(db_engine, child_id):
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO intervention_records "
            "(child_id, position, error_type, intervention_id, reward, outcome) "
            "VALUES (:c, 0, 'repetition', 'sentence_shortening', NULL, 'maybe')"
        ), {"c": child_id})


def test_deleting_the_child_removes_its_engine_data(db_engine, child_id):
    _save(db_engine, child_id, _populated())
    with db_engine.begin() as conn:
        conn.execute(text("DELETE FROM children WHERE id = :c"), {"c": child_id})
        for table in ("reading_sessions", "learner_intervention_states",
                      "effectiveness_cells", "intervention_records"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0, table
