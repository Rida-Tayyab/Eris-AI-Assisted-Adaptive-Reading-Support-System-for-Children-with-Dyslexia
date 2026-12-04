"""Assessment API, live listening (ASM-9): the mic check and "listen now".

The app never records. It shows the item, and when the child is ready it calls one of these;
the speech worker (app/speech/worker.py, ASM-6/7) listens on the microphone, runs the models,
and the answer is converted (app/speech/assessment_converter.py, ASM-8) and stored through the
same submit logic as every other answer (app/assessment/service.py).

    POST /sessions/{id}/mic-check   -> {status: passed, next}  | {status: too_quiet, next: null}
    POST /sessions/{id}/listen      {item_id, target}
                                    -> {status: stored, response_id, duplicate, next}
                                     | {status: move_closer, next: null}

Order, as in the reading-session listen route: (1) a short locked check that this is the served
spoken item (or the mic check), committed at once, so no lock or transaction is held while the
worker records (up to client.listen_timeout_s); (2) the worker; (3) a new short transaction that
re-checks and stores. Worker missing or down -> 503 `speech_unavailable` and nothing is stored.

Nothing heard for a served item: the first time, nothing is stored and the reply is move_closer
(the app shows the move-closer message and calls /listen again); the second time the answer is
stored as wrong with reason no_response. The server remembers the first time per served item.
"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.api.sessions import (
    _ERROR_DOCS,
    DB,
    StepOut,
    TargetKind,
    _http_error,
    _step_out,
    _Strict,
    passage_to_service,
    speech_to_service,
)
from app.assessment import service
from app.config import get_config
from app.speech import assessment_converter as conv
from app.speech.client import (
    AsrClient,
    AsrMicBusy,
    AsrRejectedAudio,
    AsrUnavailable,
    get_speech_client,
)

router = APIRouter(prefix="/sessions", tags=["assessment-sessions"])
Speech = Annotated[AsrClient | None, Depends(get_speech_client)]


class ListenBody(_Strict):
    item_id: int = Field(description="The served item's item_id (a spoken item or the passage).")
    target: TargetKind = Field(description="The served item's `target`: item or passage.")


class MicCheckOut(BaseModel):
    status: Literal["passed", "too_quiet"] = Field(
        description="passed: the microphone heard the child; Stage 1 starts (`next`). "
        "too_quiet: nothing was stored; show the move-closer message and call again."
    )
    next: StepOut | None = Field(description="The next step when passed; null when too quiet.")


class ListenOut(BaseModel):
    status: Literal["stored", "move_closer"] = Field(
        description="stored: the answer is scored and stored (a second 'nothing heard' is stored "
        "as wrong, reason no_response). move_closer: nothing was heard and nothing stored; show "
        "the move-closer message and call /listen again for the same item."
    )
    response_id: int | None = Field(None, description="The stored answer (null for move_closer).")
    duplicate: bool = Field(False, description="This answer was already stored; nothing added "
                                               "and the worker was not asked again.")
    next: StepOut | None = Field(description="The next step once stored; null for move_closer.")


def _refuse(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(code, {"code": name, "message": message})


_UNAVAILABLE = {"description": "`speech_unavailable`: no speech worker is configured "
                               "(ERIS_ASR_URL), or it is unreachable, has not loaded its models, "
                               "or did not answer in time. Nothing was stored."}
_BUSY = {"description": "`microphone_busy`: the worker's microphone is recording for another "
                        "request. Also as for /responses: `session_finished`, `item_not_served`, "
                        "`config_changed`, `mic_check_not_due`; and, as from next-item, "
                        "`content_exhausted` when the answer was stored but there is no next "
                        "item (call /finish)."}
_REJECTED = {"description": "`analysis_rejected`: the worker's answer could not be used; "
                            "nothing was stored."}


def _worker_call(speech: AsrClient | None, call):
    if speech is None:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "speech_unavailable",
                      "No speech-model worker is configured (ERIS_ASR_URL).")
    try:
        return call(speech)
    except AsrMicBusy as error:
        raise _refuse(status.HTTP_409_CONFLICT, "microphone_busy",
                      f"The microphone is busy: {error}") from None
    except AsrRejectedAudio as error:
        raise _refuse(status.HTTP_502_BAD_GATEWAY, "analysis_rejected",
                      f"The speech-model worker refused the request: {error}") from None
    except AsrUnavailable as error:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "speech_unavailable",
                      f"The speech-model worker is not available: {error}") from None


def _next(db: Session, session_id: int) -> StepOut:
    """The step after a stored answer. The answer is already committed: if the session cannot
    go on (content_exhausted, config_changed) the reply is that 409, as from next-item, and
    sending the answer again returns it as a duplicate."""
    try:
        step = service.next_step(db, session_id)
        db.commit()
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    return _step_out(session_id, step)


@router.post(
    "/{session_id}/mic-check",
    response_model=MicCheckOut,
    responses={404: _ERROR_DOCS[404], 409: _BUSY, 502: _REJECTED, 503: _UNAVAILABLE},
)
def mic_check(session_id: int, db: DB, speech: Speech) -> MicCheckOut:
    """The worker listens for a moment. next-item serves the mic check step first, and Stage 1
    only after one passes; a quiet one stores nothing. Called again after it passed, it answers
    passed without listening."""
    try:
        due = service.mic_check_due(db, session_id)
        db.commit()
        if not due:
            return MicCheckOut(status="passed", next=_next(db, session_id))
        heard = _worker_call(speech, lambda s: s.mic_check())
        if not isinstance(heard, dict) or not isinstance(heard.get("ok"), bool):
            raise _refuse(status.HTTP_502_BAD_GATEWAY, "analysis_rejected",
                          f"The mic check answer was not understood: {heard!r}")
        passed = service.store_mic_check(db, session_id, passed=heard["ok"],
                                         peak_rms=heard.get("peak_rms"))
        db.commit()
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    if not passed:
        return MicCheckOut(status="too_quiet", next=None)
    return MicCheckOut(status="passed", next=_next(db, session_id))


@router.post(
    "/{session_id}/listen",
    response_model=ListenOut,
    responses={
        404: _ERROR_DOCS[404],
        409: _BUSY,
        422: {"description": "`not_a_speech_item`: the served item is tapped (send it to "
                             "/responses) or is the mic check (use /mic-check). Also FastAPI's "
                             "own body validation."},
        502: _REJECTED,
        503: _UNAVAILABLE,
    },
)
def listen(session_id: int, body: ListenBody, db: DB, speech: Speech) -> ListenOut:
    """Listen for the answer to the served spoken item (1A, 1D, 2A-2E, the practice word) or the
    passage (read once: Stages 3 and 4), then score and store it. Sending it again after it was
    stored returns the stored answer without listening."""
    try:
        target = service.listen_target(db, session_id, body.item_id, body.target)
        db.commit()  # nothing is held while the worker records
        if target.stored is not None:
            return ListenOut(status="stored", response_id=target.stored.response_id,
                             duplicate=True, next=_next(db, session_id))
        served, config = target.served, get_config()
        if served.response_type == "passage":
            heard = _worker_call(speech, lambda s: s.listen_passage(target.text, served.item_id))
        else:
            call = conv.ENGINE_CALL_FOR_TASK[served.task_code]
            heard = _worker_call(speech, lambda s: s.listen_item(call, target.text,
                                                                 served.item_id, target.level))
        try:
            was_heard = isinstance(heard, dict) and heard.get("heard") is True
            if not was_heard and heard != {"heard": False}:
                raise conv.ConversionError(f"not a worker answer: {heard!r}")
            sr = pr = None
            if was_heard and served.response_type == "passage":
                pr = passage_to_service(conv.passage_result(heard, config))
            elif was_heard:
                sr = speech_to_service(
                    conv.speech_result(served.task_code, heard, target.text, config))
        except (conv.ConversionError, ValidationError, KeyError, TypeError, ValueError) as error:
            raise _refuse(status.HTTP_502_BAD_GATEWAY, "analysis_rejected",
                          f"The speech-model worker's answer was not accepted: {error}") from None
        listened = service.store_listened(db, session_id, body.item_id, body.target,
                                          heard=was_heard, speech=sr, passage=pr)
        db.commit()
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    if listened.status == "move_closer":
        return ListenOut(status="move_closer", next=None)
    stored = listened.submitted
    return ListenOut(status="stored", response_id=stored.response_id,
                     duplicate=stored.duplicate, next=_next(db, session_id))
