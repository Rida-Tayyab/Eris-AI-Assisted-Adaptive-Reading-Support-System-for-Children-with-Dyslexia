"""Save and load eris_intervention state in the database (SCRUM-129, layer 2).

Shapes (eris_intervention):
- LearnerState: {"skill_profile", "error_profile", "intervention_history"}
  -> learner_intervention_states (profiles) + intervention_records (history, by position)
- effectiveness matrix: {error_type: {intervention_id: q_value}} -> effectiveness_cells
- InterventionController.snapshot() -> reading_sessions.controller_state_json

Nothing here commits: the caller owns the transaction (an API request). Saves never
silently lose data - history is append-only (records may only gain a reward/outcome), and
a matrix cell that is stored but missing from the matrix being saved is an error.
"""
import copy
from typing import Any

from eris_intervention.session_bridge import InterventionController
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ErrorType, InterventionOutcome, ReadingSessionStatus, StudyArm
from app.db.models import (
    EffectivenessCell,
    InterventionHistoryEntry,
    LearnerInterventionState,
    ReadingSession,
)

LearnerState = dict[str, Any]
Matrix = dict[str, dict[str, float]]


class PersistenceConflict(ValueError):
    """A save would lose or rewrite data that is already stored."""


# --- learner state + matrix (per child, across sessions) ---------------------------------------


def save_learner(
    db: Session,
    child_id: int,
    learner_state: LearnerState,
    learner_matrix: Matrix,
    *,
    reading_session_id: int | None = None,
) -> None:
    """Persist a child's LearnerState and effectiveness matrix. History records not yet
    stored are attributed to reading_session_id."""
    row = db.get(LearnerInterventionState, child_id)
    if row is None:
        row = LearnerInterventionState(child_id=child_id)
        db.add(row)
    # New objects (not in-place edits) so SQLAlchemy sees the JSON change.
    row.skill_profile_json = copy.deepcopy(learner_state["skill_profile"])
    row.error_profile_json = copy.deepcopy(learner_state["error_profile"])

    _save_matrix(db, child_id, learner_matrix)
    _save_history(db, child_id, learner_state["intervention_history"], reading_session_id)
    db.flush()


def _save_matrix(db: Session, child_id: int, learner_matrix: Matrix) -> None:
    cells = db.scalars(select(EffectivenessCell).where(EffectivenessCell.child_id == child_id))
    stored = {(cell.error_type.value, cell.intervention_id): cell for cell in cells}
    wanted = {
        (error_type, intervention_id): q
        for error_type, cells in learner_matrix.items()
        for intervention_id, q in cells.items()
    }
    missing = sorted(set(stored) - set(wanted))
    if missing:
        raise PersistenceConflict(
            f"child {child_id}: saving would delete stored effectiveness cells {missing}"
        )
    for (error_type, intervention_id), q in wanted.items():
        cell = stored.get((error_type, intervention_id))
        if cell is None:
            db.add(EffectivenessCell(
                child_id=child_id, error_type=ErrorType(error_type),
                intervention_id=intervention_id, q_value=float(q),
            ))
        else:
            cell.q_value = float(q)


def _save_history(
    db: Session, child_id: int, history: list[dict[str, Any]], reading_session_id: int | None,
) -> None:
    stored = list(db.scalars(
        select(InterventionHistoryEntry)
        .where(InterventionHistoryEntry.child_id == child_id)
        .order_by(InterventionHistoryEntry.position)
    ))
    if len(stored) > len(history):
        raise PersistenceConflict(
            f"child {child_id}: {len(stored)} history records stored but only "
            f"{len(history)} being saved - history is append-only"
        )
    for position, record in enumerate(history):
        outcome = InterventionOutcome(record.get("outcome", InterventionOutcome.PENDING))
        reward = record["reward"]
        if position < len(stored):
            entry = stored[position]
            if (entry.error_type.value, entry.intervention_id) != (
                record["error_type"], record["intervention_id"],
            ):
                raise PersistenceConflict(
                    f"child {child_id}: history record {position} changed identity "
                    f"({entry.error_type.value}/{entry.intervention_id} -> "
                    f"{record['error_type']}/{record['intervention_id']})"
                )
            entry.reward, entry.outcome = reward, outcome
        else:
            db.add(InterventionHistoryEntry(
                child_id=child_id, reading_session_id=reading_session_id, position=position,
                error_type=ErrorType(record["error_type"]),
                intervention_id=record["intervention_id"], reward=reward, outcome=outcome,
            ))


def load_learner(db: Session, child_id: int) -> tuple[LearnerState, Matrix] | None:
    """The child's (LearnerState, matrix), or None if nothing has been saved for them."""
    row = db.get(LearnerInterventionState, child_id)
    if row is None:
        return None
    matrix: Matrix = {}
    for cell in db.scalars(
        select(EffectivenessCell)
        .where(EffectivenessCell.child_id == child_id)
        .order_by(EffectivenessCell.id)
    ):
        matrix.setdefault(cell.error_type.value, {})[cell.intervention_id] = cell.q_value
    history = [
        {"error_type": e.error_type.value, "intervention_id": e.intervention_id,
         "reward": e.reward, "outcome": e.outcome.value}
        for e in db.scalars(
            select(InterventionHistoryEntry)
            .where(InterventionHistoryEntry.child_id == child_id)
            .order_by(InterventionHistoryEntry.position)
        )
    ]
    state: LearnerState = {
        "skill_profile": copy.deepcopy(row.skill_profile_json),
        "error_profile": copy.deepcopy(row.error_profile_json),
        "intervention_history": history,
    }
    return state, matrix


# --- reading session (controller snapshot between requests) ------------------------------------


def create_reading_session(
    db: Session, child_id: int, controller: InterventionController, config_version: str,
) -> ReadingSession:
    session_row = ReadingSession(
        child_id=child_id, config_version=config_version,
        policy=StudyArm(controller.policy),  # what the controller will actually run
        status=ReadingSessionStatus.IN_PROGRESS,
        controller_state_json=controller.snapshot(),
    )
    db.add(session_row)
    db.flush()
    return session_row


def save_controller(
    db: Session, session_row: ReadingSession, controller: InterventionController,
) -> None:
    session_row.controller_state_json = controller.snapshot()
    db.flush()


def load_controller(
    session_row: ReadingSession, learner_state: LearnerState, learner_matrix: Matrix, rng=None,
) -> InterventionController:
    return InterventionController.restore(
        copy.deepcopy(session_row.controller_state_json), learner_state, learner_matrix, rng=rng,
    )
