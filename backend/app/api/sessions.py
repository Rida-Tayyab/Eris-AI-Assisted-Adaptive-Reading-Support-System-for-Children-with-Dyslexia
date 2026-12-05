"""Assessment sessions API (D2-4): start, next item, submit a response, finish, result.

The routes only translate HTTP to the service (app.assessment.service) and back; every decision
comes from the stage state machine (D2-2) and the profile builder (D2-3). Item payloads never
carry the expected answer or accepted variants.
"""
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.orm import Session

from app.assessment import service
from app.assessment.profile_models import (
    ErrorProfileSnapshot,
    LearnerProfile,
    SkillProfileSnapshot,
)
from app.assessment.scoring import SpeechWord
from app.db.session import get_db

router = APIRouter(prefix="/sessions", tags=["assessment-sessions"])

StepKind = Literal["mic_check", "practice", "item", "stage_transition", "finished"]
ErrorTypeName = Literal[
    "phonological_substitution",
    "visual_reversal",
    "whole_word_guessing",
    "hesitation",
    "repetition",
    "omission",
]


TargetKind = Literal["item", "passage", "question"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Requests ----------------------------------------------------------------------------------


class StartSession(_Strict):
    child_id: int


class SpeechWordIn(_Strict):
    word: str
    start: float | None = Field(None, description="Seconds; null when the recogniser gave no "
                                "timing.")
    end: float | None = None
    confidence: float | None = Field(
        None, ge=0.0, le=1.0,
        description="The recogniser's confidence in the word; null when it gives none "
        "(Nemotron does not).",
    )


class ErrorEventIn(_Strict):
    """A classified reading error (stand-in for the Day 3 error classifier)."""

    error_type: ErrorTypeName
    expected: str | None = None
    recognized: str | None = None
    confidence: float = Field(ge=0.0, le=1.0)


class SpeechResultIn(_Strict):
    """The speech pipeline's result for one spoken item. Built by the server from the speech
    worker's answer (app/speech/assessment_converter.py); never sent by a client (ASM-9)."""

    words: list[SpeechWordIn]
    speech_duration_ms: float = Field(ge=0)
    noise_flag: bool = False
    asr_model: str = Field(min_length=1)
    pipeline_version: str = Field(min_length=1)
    self_corrected: bool = False
    error_events: list[ErrorEventIn] = []
    error_detail: list[dict[str, Any]] = Field(
        [], description="What the pipeline found that is not one of the six error types (a "
        "word read as another word, an extra word). Stored with the answer; never counted.",
    )


class PassageResultIn(_Strict):
    """The speech pipeline's metrics for one read passage (Stages 3 and 4). Built by the server
    from the speech worker's answer; never sent by a client (ASM-9)."""

    words_total: int = Field(ge=0)
    words_correct: int = Field(ge=0)
    wpm: float = Field(ge=0, description="Words read correctly per minute.")
    long_pauses: int = Field(ge=0)
    long_pause_total_ms: int = Field(0, ge=0)
    self_correction_count: int = Field(0, ge=0)
    time_to_first_speech_ms: int | None = Field(None, ge=0)
    asr_model: str = Field(min_length=1)
    pipeline_version: str = Field(min_length=1)
    error_events: list[ErrorEventIn] = []
    error_detail: list[dict[str, Any]] = Field(
        [], description="As in SpeechResultIn: stored with the reading, never counted."
    )


class ResponseBody(_Strict):
    """One tapped or chosen answer (1B, 1C, 1E, S5): chosen_option, or nothing for no answer.
    Spoken items, the passage and the mic check are listened for by the server instead
    (POST /sessions/{id}/listen and /mic-check): a speech_result or passage_result is refused."""

    item_id: int
    target: TargetKind = Field(
        description="The served item's `target` (item, passage or question): ids are only "
        "unique within one kind."
    )
    attempt_no: int = Field(1, ge=1)
    response_time_ms: int | None = Field(None, ge=0)
    chosen_option: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _no_spoken_answers(cls, data: Any) -> Any:
        if isinstance(data, dict) and ({"speech_result", "passage_result"} & set(data)):
            raise ValueError(
                "speech_result and passage_result are not taken from clients: spoken answers "
                "are listened for by the server (POST /sessions/{id}/listen)"
            )
        return data


# --- Responses ---------------------------------------------------------------------------------


class ItemOut(BaseModel):
    """What the client shows. Never holds the expected answer or accepted variants."""

    item_id: int
    target: TargetKind = Field(description="What item_id refers to; send it back with the answer.")
    task_code: str
    stage_no: int
    response_type: Literal["speech", "tap", "choice", "passage"]
    attempt_no: int
    prompt: dict[str, Any]
    options: list[Any] | None = None


class ProgressOut(BaseModel):
    stage: int
    item_number: int
    items_in_stage: int


class StepOut(BaseModel):
    session_id: int
    kind: StepKind
    item: ItemOut | None = None
    progress: ProgressOut | None = None


class SessionStarted(BaseModel):
    session_id: int
    child_id: int
    status: str
    config_version: str
    started_at: datetime
    step: StepOut


class ResponseStored(BaseModel):
    response_id: int
    status: str = Field(
        description="Always 'scored': every answer is correct or wrong. Only an answer stored "
        "before that rule and sent again may show an older value."
    )
    duplicate: bool = Field(description="This answer was already stored; nothing was added.")


class DecisionOut(BaseModel):
    reading_profile: str | None
    comprehension_status: str
    decoding_level: int
    passage_level: int
    stage_reached: int
    failed_stage: int | None
    assessment_outcome: Literal["completed", "stopped_at_gate", "insufficient_data"]
    borderline_decision: bool
    stop_reason: Literal["silent_mic_check", "no_speech"] | None = Field(
        default=None,
        description="Set when the session placed nobody because no speech was heard (most "
        "likely a microphone problem): silent_mic_check or no_speech.",
    )


class SessionResultOut(BaseModel):
    session_id: int
    child_id: int
    status: Literal["finished", "stopped_early"]
    ended_at: datetime | None
    decision: DecisionOut | None
    skill_profile: SkillProfileSnapshot | None
    error_profile: ErrorProfileSnapshot | None
    learner_profile: LearnerProfile | None = Field(
        description="The child's current learner profile (unchanged by an insufficient_data or "
        "stopped session)."
    )
    learner_profile_updated: bool


# --- Mapping -----------------------------------------------------------------------------------

_ERRORS = {
    service.ChildNotFound: status.HTTP_404_NOT_FOUND,
    service.SessionNotFound: status.HTTP_404_NOT_FOUND,
    service.SessionFinished: status.HTTP_409_CONFLICT,
    service.SessionNotFinished: status.HTTP_409_CONFLICT,
    service.ItemNotServed: status.HTTP_409_CONFLICT,
    service.ContentExhausted: status.HTTP_409_CONFLICT,
    service.ConfigChanged: status.HTTP_409_CONFLICT,
    service.SessionInProgress: status.HTTP_409_CONFLICT,
    service.AssessmentDone: status.HTTP_409_CONFLICT,
    service.MicCheckNotDue: status.HTTP_409_CONFLICT,
    service.InvalidResponse: 422,
    service.NotASpeechItem: 422,
}

_ERROR_DOCS = {
    404: {"description": "Unknown session (or child, when starting)."},
    409: {
        "description": "detail.code: `session_finished`, `item_not_served`, "
        "`session_not_finished`, `content_exhausted` (the content bank has no more items of the "
        "requested kind) or `config_changed`."
    },
    422: {"description": "Invalid body, or an answer of the wrong kind for the served item "
                         "(detail.code `invalid_response`, or `not_a_speech_item` for a spoken "
                         "item: those go through /listen)."},
}


def _http_error(db: Session, exc: service.AssessmentError) -> HTTPException:
    db.rollback()
    code = next(c for cls, c in _ERRORS.items() if isinstance(exc, cls))
    return HTTPException(code, {"code": exc.code, "message": exc.message, **exc.detail})


def _step_out(session_id: int, step: service.Step) -> StepOut:
    item = progress = None
    if step.item is not None:
        s = step.item
        item = ItemOut(
            item_id=s.item_id,
            target=s.target,
            task_code=s.task_code,
            stage_no=s.stage_no,
            response_type=s.response_type,
            attempt_no=s.attempt_no,
            prompt=s.prompt,
            options=s.options,
        )
    if step.progress is not None:
        progress = ProgressOut(**vars(step.progress))
    return StepOut(session_id=session_id, kind=step.kind, item=item, progress=progress)


def _result_out(result: service.SessionResult) -> SessionResultOut:
    s = result.session
    return SessionResultOut(
        session_id=s.id,
        child_id=s.child_id,
        status=s.status,
        ended_at=s.ended_at,
        decision=result.decision,
        skill_profile=result.skill_profile,
        error_profile=result.error_profile,
        learner_profile=result.learner_profile,
        learner_profile_updated=result.learner_profile_updated,
    )


def speech_to_service(sr: SpeechResultIn) -> service.SpeechResultIn:
    return service.SpeechResultIn(
        words=[SpeechWord(w.word, w.start, w.end, w.confidence) for w in sr.words],
        speech_duration_ms=sr.speech_duration_ms,
        asr_model=sr.asr_model,
        pipeline_version=sr.pipeline_version,
        noise_flag=sr.noise_flag,
        self_corrected=sr.self_corrected,
        error_events=[e.model_dump() for e in sr.error_events],
        error_detail=list(sr.error_detail),
    )


def passage_to_service(pr: PassageResultIn) -> service.PassageResultIn:
    return service.PassageResultIn(**pr.model_dump())


def _to_service(body: ResponseBody) -> service.ResponseIn:
    return service.ResponseIn(
        item_id=body.item_id,
        target=body.target,
        attempt_no=body.attempt_no,
        response_time_ms=body.response_time_ms,
        chosen_option=body.chosen_option,
    )


DB = Annotated[Session, Depends(get_db)]


# --- Routes ------------------------------------------------------------------------------------


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=SessionStarted,
    responses={
        404: _ERROR_DOCS[404],
        409: {"description": "detail.code is `session_in_progress`: the child already has an "
                             "assessment in progress (detail.session_id); resume it with "
                             "next-item. Or `assessment_done`: the child has already been "
                             "placed by an assessment (detail.session_id is that one); it runs "
                             "once per child, and reading sessions carry on from it."},
    },
)
def start(body: StartSession, db: DB) -> SessionStarted:
    """Start a child's assessment. The first step is the mic check, then the practice item.
    The assessment runs once per child: a child it has placed gets 409 `assessment_done`. A
    child has at most one assessment in progress, and an unfinished one is resumed (409
    `session_in_progress` with its id), not started again. One that placed nobody (insufficient
    data, or finished early) lets a new one start."""
    try:
        session, step = service.start_session(db, body.child_id)
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    db.commit()
    return SessionStarted(
        session_id=session.id,
        child_id=session.child_id,
        status=session.status,
        config_version=session.config_version,
        started_at=session.started_at,
        step=_step_out(session.id, step),
    )


@router.get("/{session_id}/next-item", response_model=StepOut, responses=_ERROR_DOCS)
def next_item(session_id: int, db: DB) -> StepOut:
    """The next step. Asking again without answering returns the same step."""
    try:
        step = service.next_step(db, session_id)
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    db.commit()
    return _step_out(session_id, step)


@router.post("/{session_id}/responses", response_model=ResponseStored, responses=_ERROR_DOCS)
def submit(session_id: int, body: ResponseBody, db: DB) -> ResponseStored:
    """Score and store one tapped or chosen answer (1B, 1C, 1E, S5). Sending the same item_id
    and attempt_no again returns the stored result without adding a row. Spoken items, the
    passage and the mic check are refused here (422 `not_a_speech_item`): the server listens
    for them through /listen and /mic-check."""
    try:
        stored = service.submit_response(db, session_id, _to_service(body))
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    db.commit()
    return ResponseStored(
        response_id=stored.response_id,
        status=stored.status.value,
        duplicate=stored.duplicate,
    )


@router.post("/{session_id}/finish", response_model=SessionResultOut, responses=_ERROR_DOCS)
def finish(session_id: int, db: DB) -> SessionResultOut:
    """Confirm a completed assessment and store its profiles in one transaction, or end it early
    (then no profiles are stored and the learner profile is left as it was). Always closes an
    open session, also one that cannot continue (`content_exhausted`, `config_changed`)."""
    try:
        result = service.finish_session(db, session_id)
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    db.commit()
    return _result_out(result)


@router.get("/{session_id}/result", response_model=SessionResultOut, responses=_ERROR_DOCS)
def result(session_id: int, db: DB) -> SessionResultOut:
    """The decision and profiles of a finished session."""
    try:
        return _result_out(service.get_result(db, session_id))
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
