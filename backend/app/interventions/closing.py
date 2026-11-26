"""Closing a reading session (SCRUM-132).

Inside the caller's transaction:

1. Lock the session row (same guard as submitting a segment), so a close cannot interleave
   with a segment for the same session.
2. Already closed: nothing changes, and the same summary is returned with
   already_closed=True. A close that timed out on the phone and is retried must not look
   like a failure.
3. Otherwise restore the controller and call close(): every intervention still waiting for
   its recovery window gets outcome "session_ended" - no reward, no Q-value change. Save
   learner state and snapshot (SCRUM-129 layer), set status closed and ended_at.

The next session for the child loads the learner state exactly as it stood at close.
"""
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.enums import ReadingSessionStatus
from app.db.models import InterventionHistoryEntry, ReadingSegment, ReadingSession
from app.interventions.persistence import (
    load_controller,
    load_learner,
    save_controller,
    save_learner,
)
from app.interventions.segments import SessionNotFound


@dataclass(frozen=True)
class SessionSummary:
    segments: int
    interventions_shown: int
    # This session's unscored outcomes: {"inconclusive": n, "session_ended": n}.
    unresolved_counts: dict[str, int]


@dataclass(frozen=True)
class ClosedSession:
    session: ReadingSession
    already_closed: bool
    summary: SessionSummary


def session_summary(db: Session, row: ReadingSession) -> SessionSummary:
    """Read from the stored data, so a first close and a retried close report the same."""
    segments = db.scalar(
        select(func.count()).select_from(ReadingSegment)
        .where(ReadingSegment.reading_session_id == row.id)
    )
    shown = db.scalar(
        select(func.count()).select_from(InterventionHistoryEntry)
        .where(InterventionHistoryEntry.reading_session_id == row.id)
    )
    return SessionSummary(
        segments=segments,
        interventions_shown=shown,
        unresolved_counts=dict(row.controller_state_json["state"]["unresolved_counts"]),
    )


def close_reading_session(db: Session, session_id: int) -> ClosedSession:
    row = db.scalars(
        select(ReadingSession).where(ReadingSession.id == session_id).with_for_update()
    ).first()
    if row is None:
        raise SessionNotFound(session_id)
    if row.status is ReadingSessionStatus.CLOSED:
        return ClosedSession(row, already_closed=True, summary=session_summary(db, row))

    loaded = load_learner(db, row.child_id)
    if loaded is None:  # starting a session always saves the learner (SCRUM-130)
        raise RuntimeError(f"reading session {session_id} has no saved learner state")
    learner_state, learner_matrix = loaded
    controller = load_controller(row, learner_state, learner_matrix)  # close() draws no rng
    controller.close()

    save_learner(db, row.child_id, learner_state, learner_matrix, reading_session_id=row.id)
    save_controller(db, row, controller)
    row.status = ReadingSessionStatus.CLOSED
    row.ended_at = func.now()
    db.flush()
    db.refresh(row, ["ended_at"])  # the database's now(), not the app server's clock
    return ClosedSession(row, already_closed=False, summary=session_summary(db, row))
