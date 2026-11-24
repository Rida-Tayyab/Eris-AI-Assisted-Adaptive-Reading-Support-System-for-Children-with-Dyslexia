"""Adaptive reading sessions API (SCRUM-130: start a session)."""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.session import get_db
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
