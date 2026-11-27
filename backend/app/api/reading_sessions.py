"""Adaptive reading sessions API: start (SCRUM-130), submit a segment (SCRUM-131), close
(SCRUM-132)."""
from datetime import datetime
from typing import Annotated, Any, Literal

from eris.error_types import ERROR_TYPE_NORMALIZATION, NON_ERROR_TYPES
from eris_intervention.library import get_intervention
from eris_intervention.types import DEFAULT_ERROR_TYPES
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.interventions.closing import close_reading_session
from app.interventions.segments import (
    SegmentConflict,
    SessionNotFound,
    SessionNotInProgress,
    submit_segment,
)
from app.interventions.sessions import (
    AssessmentRequired,
    ChildNotFound,
    SessionInProgress,
    start_reading_session,
)

router = APIRouter(prefix="/reading-sessions", tags=["reading-sessions"])


class StartReadingSession(BaseModel):
    child_id: int


class ReadingSessionStarted(BaseModel):
    reading_session_id: int
    child_id: int
    status: str
    started_at: datetime
    config_version: str
    learner_state_source: Literal["assessment", "saved"]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ReadingSessionStarted,
    responses={
        404: {"description": "No child with this id."},
        409: {"description": "detail.code is `assessment_required` (no finished assessment "
                             "yet) or `session_in_progress` (detail.reading_session_id is the "
                             "open session to continue)."},
    },
)
def start(
    body: StartReadingSession, db: Annotated[Session, Depends(get_db)]
) -> ReadingSessionStarted:
    try:
        started = start_reading_session(db, body.child_id)
    except ChildNotFound:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Child not found.") from None
    except AssessmentRequired:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "assessment_required",
             "message": "An assessment is needed before reading sessions can start."},
        ) from None
    except SessionInProgress as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "session_in_progress",
             "message": "A reading session is already in progress for this child.",
             "reading_session_id": exc.session_id},
        ) from None
    row = started.session
    db.commit()
    return ReadingSessionStarted(
        reading_session_id=row.id,
        child_id=row.child_id,
        status=row.status.value,
        started_at=row.started_at,
        config_version=row.config_version,
        learner_state_source=started.learner_state_source,
    )


# --- SCRUM-131: submit one segment ------------------------------------------------------------

# The six error types, plus what the error-detection pipeline (eris/) also emits:
# phonological_omission (folded into phonological_substitution by the controller) and
# word_substitution / insertion (not error types; the controller ignores them).
ACCEPTED_ERROR_TYPES = (
    frozenset(DEFAULT_ERROR_TYPES) | set(ERROR_TYPE_NORMALIZATION) | NON_ERROR_TYPES
)
Reliability = Literal["low", "candidate", "medium", "high"]


class CandidateError(BaseModel):
    """One detected error, as eris/pipeline.py produces it. Only `type` and `reliability` are
    required: the pipeline's fields differ by type (a repetition has `heard` and
    `after_word_index` instead of `word`), and its other fields are kept as sent."""

    model_config = ConfigDict(extra="allow")

    type: str
    reliability: Reliability
    word: str | None = None
    word_index: int | None = None
    expected: str | None = None
    start: float | None = None
    end: float | None = None
    evidence: list[str] | None = None

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in ACCEPTED_ERROR_TYPES:
            raise ValueError(f"unknown error type {value!r}; expected one of "
                             f"{sorted(ACCEPTED_ERROR_TYPES)}")
        return value


class SubmitSegment(BaseModel):
    segment_id: str = Field(min_length=1, max_length=128)
    candidate_errors: list[CandidateError]


class TriggeredIntervention(BaseModel):
    error_type: str
    intervention_id: str
    word: str | None
    label: str
    modality: str
    delivery: str


class SegmentProcessed(BaseModel):
    reading_session_id: int
    segment_id: str
    position: int
    # True when this segment_id was already processed: the stored result is returned as is.
    replayed: bool
    # Zero or more (at most assessment_config.json intervention.max_interventions_per_segment).
    interventions: list[TriggeredIntervention]


def _describe(triggered: dict[str, Any]) -> TriggeredIntervention:
    spec = get_intervention(triggered["intervention_id"])
    return TriggeredIntervention(
        error_type=triggered["error_type"], intervention_id=spec.id, word=triggered["word"],
        label=spec.label, modality=spec.modality, delivery=spec.delivery,
    )


@router.post(
    "/{reading_session_id}/segments",
    response_model=SegmentProcessed,
    responses={
        404: {"description": "No reading session with this id."},
        409: {"description": "detail.code is `session_not_in_progress` (the session is "
                             "closed) or `segment_conflict` (this segment_id was already "
                             "submitted with different candidate_errors)."},
    },
)
def submit(
    reading_session_id: int, body: SubmitSegment, db: Annotated[Session, Depends(get_db)]
) -> SegmentProcessed:
    errors = [e.model_dump(exclude_unset=True) for e in body.candidate_errors]  # as sent
    try:
        result = submit_segment(db, reading_session_id, body.segment_id, errors)
    except SessionNotFound:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading session not found.") from None
    except SessionNotInProgress as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "session_not_in_progress",
             "message": f"This reading session is {exc.status.value}; it takes no more "
                        "segments.",
             "status": exc.status.value},
        ) from None
    except SegmentConflict:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "segment_conflict",
             "message": "This segment_id was already submitted with different errors."},
        ) from None
    segment = result.segment
    response = SegmentProcessed(
        reading_session_id=segment.reading_session_id,
        segment_id=segment.segment_id,
        position=segment.position,
        replayed=result.replayed,
        interventions=[_describe(t) for t in segment.interventions_json],
    )
    db.commit()
    return response


# --- SCRUM-132: close a session ---------------------------------------------------------------


class ReadingSessionClosed(BaseModel):
    reading_session_id: int
    status: str
    started_at: datetime
    ended_at: datetime
    # True when the session was already closed: nothing changed, the same summary is returned.
    already_closed: bool
    segments: int
    interventions_shown: int
    # Interventions this session that were never scored, by reason.
    unresolved_counts: dict[str, int]


@router.post(
    "/{reading_session_id}/close",
    response_model=ReadingSessionClosed,
    responses={404: {"description": "No reading session with this id."}},
)
def close(
    reading_session_id: int, db: Annotated[Session, Depends(get_db)]
) -> ReadingSessionClosed:
    try:
        result = close_reading_session(db, reading_session_id)
    except SessionNotFound:
        db.rollback()
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading session not found.") from None
    row, summary = result.session, result.summary
    response = ReadingSessionClosed(
        reading_session_id=row.id,
        status=row.status.value,
        started_at=row.started_at,
        ended_at=row.ended_at,
        already_closed=result.already_closed,
        segments=summary.segments,
        interventions_shown=summary.interventions_shown,
        unresolved_counts=summary.unresolved_counts,
    )
    db.commit()
    return response
