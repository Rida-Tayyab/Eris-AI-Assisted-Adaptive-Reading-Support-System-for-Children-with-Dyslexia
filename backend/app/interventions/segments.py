"""Submitting one segment to a reading session (SCRUM-131).

The segment arrives as the error-detection output (candidate_errors), never audio, so nothing
here loads a speech model. Steps, inside the caller's transaction:

1. Lock the session row, so two requests for the same session cannot both read, update and
   save the learner state at once.
2. A segment_id already stored for this session is answered from that row (a client retry)
   and never processed twice. The same id with different errors is a conflict.
3. Only an in-progress session accepts new segments.
4. Restore the controller, run on_segment_done(), and save learner state, matrix, controller
   snapshot and the segment row (the SCRUM-129 persistence layer).

Randomness: the controller's exploration draws only from the rng it is given. Each segment
gets a fresh Random seeded with "<session id>:<position>", so the same session replays the
same choices (a fresh database gives the same ids), with nothing extra stored.
"""
import copy
import random
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import ReadingSessionStatus
from app.db.models import ReadingSegment, ReadingSession
from app.interventions.persistence import (
    load_controller,
    load_learner,
    save_controller,
    save_learner,
)


class SessionNotFound(LookupError):
    pass


class SessionNotInProgress(Exception):
    def __init__(self, status: ReadingSessionStatus) -> None:
        super().__init__(f"reading session is {status.value}, not in progress")
        self.status = status


class SegmentConflict(Exception):
    """This segment_id was already submitted with different candidate_errors."""


@dataclass(frozen=True)
class SubmittedSegment:
    segment: ReadingSegment
    replayed: bool  # True: answered from the stored row, not processed again


def segment_rng(session_id: int, position: int) -> random.Random:
    # A str seed is hashed with SHA-512, so it does not depend on PYTHONHASHSEED.
    return random.Random(f"{session_id}:{position}")


def submit_segment(
    db: Session, session_id: int, segment_id: str, candidate_errors: list[dict[str, Any]],
    *, recording_ms: int | None = None, speech_ms: int | None = None,
    words_recognised: bool | None = None,
) -> SubmittedSegment:
    """The keyword arguments describe a recording: how long the reading took, and whether the
    word recogniser ran on it."""
    row = db.scalars(
        select(ReadingSession).where(ReadingSession.id == session_id).with_for_update()
    ).first()
    if row is None:
        raise SessionNotFound(session_id)

    stored = db.scalars(
        select(ReadingSegment).where(
            ReadingSegment.reading_session_id == session_id,
            ReadingSegment.segment_id == segment_id,
        )
    ).first()
    if stored is not None:
        if stored.candidate_errors_json != candidate_errors:
            raise SegmentConflict(segment_id)
        return SubmittedSegment(stored, replayed=True)

    if row.status is not ReadingSessionStatus.IN_PROGRESS:
        raise SessionNotInProgress(row.status)

    loaded = load_learner(db, row.child_id)
    if loaded is None:  # starting a session always saves the learner (SCRUM-130)
        raise RuntimeError(f"reading session {session_id} has no saved learner state")
    learner_state, learner_matrix = loaded

    position = row.controller_state_json["state"]["segments_seen"]
    controller = load_controller(
        row, learner_state, learner_matrix, rng=segment_rng(row.id, position)
    )
    triggered = controller.on_segment_done(
        {"segment_id": segment_id, "candidate_errors": copy.deepcopy(candidate_errors)}
    )

    save_learner(db, row.child_id, learner_state, learner_matrix, reading_session_id=row.id)
    save_controller(db, row, controller)
    segment = ReadingSegment(
        reading_session_id=row.id, segment_id=segment_id, position=position,
        candidate_errors_json=copy.deepcopy(candidate_errors),
        interventions_json=copy.deepcopy(triggered),
        recording_ms=recording_ms, speech_ms=speech_ms, words_recognised=words_recognised,
    )
    db.add(segment)
    db.flush()
    return SubmittedSegment(segment, replayed=False)
