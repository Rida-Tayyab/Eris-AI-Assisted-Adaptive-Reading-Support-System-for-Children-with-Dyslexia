"""Adaptive reading sessions API: start (SCRUM-130), submit a segment (SCRUM-131), close
(SCRUM-132), submit a recorded segment through the speech-model worker (SCRUM-150), and list
a child's past sessions (RS-3)."""
import base64
import binascii
import io
import wave
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Any, Literal

from eris.error_types import ERROR_TYPE_NORMALIZATION, NON_ERROR_TYPES
from eris_intervention.library import get_intervention
from eris_intervention.types import DEFAULT_ERROR_TYPES
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assessment.profile_models import ReadingEnvironment
from app.config import get_config
from app.db.enums import ReadingSessionStatus
from app.db.models import ReadingSegment, ReadingSession
from app.db.session import get_db
from app.interventions.arms import ArmConflict
from app.interventions.closing import close_reading_session
from app.interventions.history import past_sessions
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
from app.reading.passages import passage_for_session, passage_payload
from app.speech.client import AsrClient, AsrRejectedAudio, AsrUnavailable, get_speech_client

router = APIRouter(prefix="/reading-sessions", tags=["reading-sessions"])


class StartReadingSession(BaseModel):
    child_id: int
    policy: Literal["adaptive", "fixed"] | None = Field(
        default=None,
        description="For internal testing only; the app leaves it out. Left out, the session runs "
        "under the child's study arm, assigned at random at their first session (EVAL-2). "
        "Given for a child with no arm yet, it forces that arm for all their sessions. "
        '"fixed" is the evaluation baseline: the top-ranked help every time, and no learning.',
    )


class ReadingSessionStarted(BaseModel):
    reading_session_id: int
    child_id: int
    status: str
    started_at: datetime
    config_version: str
    learner_state_source: Literal["assessment", "saved"]
    # The passage this session reads (SCRUM-186): GET /reading-sessions/{id}/passage.
    passage_id: str
    reading_environment: ReadingEnvironment | None = Field(
        description="How to show the text, from the child's learner profile (the assessment's "
        "result, ASM-11): text_complexity, reading_unit_size, max_sentence_words, "
        "illustration_density, font_size_pt, letter_spacing, activity_type. Null only for a "
        "child whose saved reading state has no placed learner profile behind it."
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ReadingSessionStarted,
    responses={
        404: {"description": "No child with this id."},
        409: {"description": "detail.code is `assessment_required` (no finished assessment "
                             "yet), `session_in_progress` (detail.reading_session_id is the "
                             "open session to continue) or `arm_conflict` (a policy was given "
                             "that is not the child's study arm, detail.study_arm)."},
    },
)
def start(
    body: StartReadingSession, db: Annotated[Session, Depends(get_db)]
) -> ReadingSessionStarted:
    try:
        started = start_reading_session(db, body.child_id, policy=body.policy)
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
    except ArmConflict as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "arm_conflict",
             "message": "This child already has a study arm; leave `policy` out.",
             "study_arm": exc.arm},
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
        passage_id=row.passage_id,
        reading_environment=started.reading_environment,
    )


# --- SCRUM-186: the passage a session reads ---------------------------------------------------


class PassageToken(BaseModel):
    text: str
    # The word's number, as the speech pipeline numbers it (so a candidate error's word_index
    # names it); None for the text between words.
    word_index: int | None
    # The word's phones, as the speech pipeline makes them; None between words, or when the
    # phones are not available (no eSpeak NG on the server).
    phones: list[str] | None


class PassageSentence(BaseModel):
    number: int
    # The segment_id to send this sentence's reading under. A retake needs a new one: this id
    # plus a "-..." suffix (e.g. "-take-2"), so it is still known as this sentence.
    segment_id: str
    text: str
    tokens: list[PassageToken]
    # The picture of the page this sentence starts on (a path on this server), or None.
    image_url: str | None


class ReadingPassage(BaseModel):
    reading_session_id: int
    passage_id: str
    title: str
    level: str
    sentences: list[PassageSentence]


@router.get(
    "/{reading_session_id}/passage",
    response_model=ReadingPassage,
    responses={404: {"description": "No reading session with this id."}},
)
def passage(
    reading_session_id: int, db: Annotated[Session, Depends(get_db)]
) -> ReadingPassage:
    """The passage the session reads, sentence by sentence, each with its words (numbered as
    the speech pipeline numbers them) and their phones."""
    row = db.get(ReadingSession, reading_session_id)
    if row is None:
        raise _session_not_found()
    passage_id = passage_for_session(db, row)
    response = ReadingPassage(reading_session_id=row.id, **passage_payload(passage_id))
    db.commit()  # a session from before passages were stored keeps the one just picked
    return response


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
    return _submit(db, reading_session_id, body.segment_id, errors)


def _submit(
    db: Session, reading_session_id: int, segment_id: str, errors: list[dict[str, Any]],
    *, recording_ms: int | None = None, speech_ms: int | None = None,
    words_recognised: bool | None = None,
) -> SegmentProcessed:
    """submit_segment() and its outcome as the API answers it - shared by /segments and
    /segments/listen, so both refuse and replay identically. Commits on success."""
    try:
        result = submit_segment(db, reading_session_id, segment_id, errors,
                                recording_ms=recording_ms, speech_ms=speech_ms,
                                words_recognised=words_recognised)
    except SessionNotFound:
        db.rollback()
        raise _session_not_found() from None
    except SessionNotInProgress as exc:
        db.rollback()
        raise _session_not_in_progress(exc.status) from None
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


def _session_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Reading session not found.")


def _session_not_in_progress(session_status: ReadingSessionStatus) -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        {"code": "session_not_in_progress",
         "message": f"This reading session is {session_status.value}; it takes no more "
                    "segments.",
         "status": session_status.value},
    )


# --- SCRUM-150: submit a recorded segment ------------------------------------------------------
#
# The recording goes to the speech-model worker (app/speech/worker.py, its own process on the
# model environment), which runs eris.service.assess(); the candidate_errors it returns go to
# the same submit_segment() as /segments. Order matters:
#   1. the recording is checked (format and length) before anything else;
#   2. a read-only look at the session: unknown -> 404; this segment_id already stored -> its
#      stored result, nothing analysed again; not in progress -> 409. That transaction then
#      ends, so no row lock or open transaction is held while the worker runs (seconds);
#   3. the worker; a failed analysis submits nothing;
#   4. submit_segment() in its own short transaction, which locks and re-checks everything.
# Nothing here keeps the audio, the transcript or the reference text. How long the recording and
# the speech in it were is kept, as two numbers (reading speed).

# The worker's audio contract (app/speech/worker.py decode_wav): 16 kHz mono 16-bit PCM WAV.
SAMPLE_RATE = 16000
# Room for a WAV header with extra chunks, on top of the PCM data, in the pre-decoding size cap.
WAV_HEADER_ALLOWANCE = 64 * 1024


class ListenSegment(BaseModel):
    segment_id: str = Field(min_length=1, max_length=128)
    # The sentence the child was shown. The API has no segment -> sentence mapping of its own.
    reference_text: str = Field(min_length=1, max_length=2000)
    # base64 of a 16 kHz mono 16-bit PCM WAV.
    wav_base64: str = Field(min_length=1)

    @field_validator("reference_text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reference_text is blank")
        return value


class SegmentAnalysis(BaseModel):
    # degraded: one branch of the pipeline failed and the other still ran; submitted all the
    # same - its errors are low-reliability, which the controller does not act on.
    status: Literal["final", "degraded"]
    transcript: str | None
    candidate_errors: list[dict[str, Any]]


class SegmentListened(SegmentProcessed):
    # None when replayed: this segment_id was already stored, so nothing was analysed.
    analysis: SegmentAnalysis | None


_CANDIDATE_ERRORS = TypeAdapter(list[CandidateError])


def _refuse(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(code, {"code": name, "message": message})


def _read_recording(wav_base64: str, max_seconds: float) -> tuple[bytes, int]:
    """The WAV bytes and their length in ms, or 413/415 - checked here, before the session or
    the worker is touched."""
    too_long = _refuse(status.HTTP_413_CONTENT_TOO_LARGE, "recording_too_long",
                       f"Recordings are limited to {max_seconds:g} seconds.")
    max_bytes = int(max_seconds * SAMPLE_RATE) * 2 + WAV_HEADER_ALLOWANCE
    if len(wav_base64) > (max_bytes + 2) // 3 * 4:  # never decode an oversized upload
        raise too_long
    not_wav = "Send the recording as base64 of a 16 kHz mono 16-bit PCM WAV."
    try:
        wav = base64.b64decode(wav_base64, validate=True)
    except (binascii.Error, ValueError):
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "not_wav", not_wav) from None
    try:
        with wave.open(io.BytesIO(wav), "rb") as reader:
            shape = (reader.getnchannels(), reader.getsampwidth(), reader.getframerate())
            frames = reader.getnframes()
    except (wave.Error, EOFError):
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "not_wav", not_wav) from None
    if shape != (1, 2, SAMPLE_RATE) or frames == 0:
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "not_wav", not_wav)
    if frames / SAMPLE_RATE > max_seconds:
        raise too_long
    return wav, round(1000 * frames / SAMPLE_RATE)


@router.post(
    "/{reading_session_id}/segments/listen",
    response_model=SegmentListened,
    responses={
        404: {"description": "No reading session with this id."},
        409: {"description": "As for /segments: `session_not_in_progress` or "
                             "`segment_conflict`."},
        413: {"description": "`recording_too_long`: over reading_speech.max_recording_s."},
        415: {"description": "`not_wav`: not base64 of a 16 kHz mono 16-bit PCM WAV."},
        422: {"description": "`analysis_failed`: the pipeline could not analyse the recording; "
                             "nothing was submitted. (Also FastAPI's own body validation.)"},
        502: {"description": "`analysis_rejected`: the worker's output is not candidate_errors "
                             "the API accepts; nothing was submitted."},
        503: {"description": "`speech_unavailable`: no worker configured (ERIS_ASR_URL), or it "
                             "is unreachable, not loaded, or did not answer in time."},
    },
)
def listen(
    reading_session_id: int,
    body: ListenSegment,
    db: Annotated[Session, Depends(get_db)],
    speech: Annotated[AsrClient | None, Depends(get_speech_client)],
) -> SegmentListened:
    wav, recording_ms = _read_recording(
        body.wav_base64, get_config()["reading_speech"]["max_recording_s"]
    )

    session_row = db.get(ReadingSession, reading_session_id)
    if session_row is None:
        db.rollback()
        raise _session_not_found()
    stored = db.scalars(select(ReadingSegment.candidate_errors_json).where(
        ReadingSegment.reading_session_id == reading_session_id,
        ReadingSegment.segment_id == body.segment_id,
    )).first()
    if stored is not None:
        # A retry: answered from the stored row, never analysed twice. A retake of the sentence
        # needs a new segment_id - the audio is not kept, so a different recording under a used
        # id cannot be told apart and gets this same stored result.
        replayed = _submit(db, reading_session_id, body.segment_id, stored)
        return SegmentListened(**replayed.model_dump(), analysis=None)
    if session_row.status is not ReadingSessionStatus.IN_PROGRESS:
        session_status = session_row.status
        db.rollback()
        raise _session_not_in_progress(session_status)
    db.rollback()  # end the read-only transaction: nothing is held while the worker runs

    if speech is None:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "speech_unavailable",
                      "No speech-model worker is configured (ERIS_ASR_URL).")
    try:
        heard = speech.assess(wav, body.reference_text, body.segment_id)
    except AsrRejectedAudio as error:
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "not_wav",
                      f"The speech models could not read the recording: {error}") from None
    except AsrUnavailable as error:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "speech_unavailable",
                      f"The speech-model worker is not available: {error}") from None

    if heard.get("status") == "failed":
        raise _refuse(status.HTTP_422_UNPROCESSABLE_CONTENT, "analysis_failed",
                      "The recording could not be analysed; nothing was submitted.")
    try:
        analysis_status = heard["status"]
        if analysis_status not in ("final", "degraded"):
            raise ValueError(f"unknown analysis status {analysis_status!r}")
        checked = _CANDIDATE_ERRORS.validate_python(heard["candidate_errors"])
    except (KeyError, TypeError, ValueError, ValidationError) as error:
        raise _refuse(status.HTTP_502_BAD_GATEWAY, "analysis_rejected",
                      f"The speech-model worker's output was not accepted: {error}") from None
    errors = [e.model_dump(exclude_unset=True) for e in checked]  # as /segments stores them

    speech_ms = heard.get("speech_ms")  # None from a worker that does not send it
    processed = _submit(
        db, reading_session_id, body.segment_id, errors, recording_ms=recording_ms,
        speech_ms=speech_ms if isinstance(speech_ms, int) and speech_ms > 0 else None,
        # The worker sends a transcript (even an empty one) only when the word recogniser ran.
        words_recognised=heard.get("transcript") is not None,
    )
    return SegmentListened(
        **processed.model_dump(),
        analysis=SegmentAnalysis(status=analysis_status, transcript=heard.get("transcript"),
                                 candidate_errors=errors),
    )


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


# --- RS-3: a child's past sessions ------------------------------------------------------------


class PastReadingSession(BaseModel):
    reading_session_id: int
    status: Literal["in_progress", "closed"]  # in_progress: one left part way
    started_at: datetime
    ended_at: datetime | None
    # None for a session with no stored passage, or one no longer in the library.
    passage_title: str | None
    sentences_read: int
    sentences_total: int
    # Words in the sentences read, and how many of them were heard as written. Both 0 when
    # the words cannot be counted. Shown to adults only.
    words_read: int
    words_as_written: int
    # Help the engine chose. Not all of it is displayed (e.g. after the last sentence).
    interventions_shown: int


class ReadingHistory(BaseModel):
    child_id: int
    # Newest first.
    sessions: list[PastReadingSession]


@router.get(
    "",
    response_model=ReadingHistory,
    responses={404: {"description": "No child with this id."}},
)
def history(child_id: int, db: Annotated[Session, Depends(get_db)]) -> ReadingHistory:
    """The child's reading sessions, read from what is stored; nothing is changed."""
    try:
        sessions = past_sessions(db, child_id)
    except ChildNotFound:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Child not found.") from None
    return ReadingHistory(
        child_id=child_id,
        sessions=[PastReadingSession(**asdict(s)) for s in sessions],
    )
