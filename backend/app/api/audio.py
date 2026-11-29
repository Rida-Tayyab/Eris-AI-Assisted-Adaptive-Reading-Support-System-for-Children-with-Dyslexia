"""Audio answers for the assessment (D3-1): POST /sessions/{id}/audio and /mic-check.

An upload is saved to a private temporary folder, prepared (app.speech.audio: 16 kHz mono WAV,
quality measures, VAD, trimming), and decided usable or not before any speech model runs. A
usable clip goes to the speech pipeline (app.speech.pipeline, on the configured ASR backend); its
output is scored with the D2-1 functions through the same service call as POST
/sessions/{id}/responses, and the answer has the same shape. A silent, too quiet, clipped or
noisy clip is not an HTTP error: it is stored as unscorable with a reason, and the usual retry
rules apply.

The temporary folder is deleted when the request ends, also on any error. A copy of the audio is
kept only when DEBUG_STORE_AUDIO is on and the child's consent_audio is true; otherwise only the
derived results (levels, timing, the score) are stored.
"""
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel

from app.api.sessions import _ERROR_DOCS, DB, ResponseStored, _http_error, stored_out
from app.assessment import service
from app.config import get_config, get_settings
from app.speech.audio import (
    AudioDecodeError,
    AudioTooLong,
    ConverterUnavailable,
    MicCheckStatus,
    PreparedAudio,
    mic_check_status,
    prepare_audio,
    to_speech_input,
)
from app.speech.pipeline import SpeechPipeline, get_speech_pipeline

router = APIRouter(prefix="/sessions", tags=["assessment-audio"])

# Parent folder of the per-request temporary folders (None: the system default). Tests point
# it at a folder of their own to check that nothing is left behind.
TEMP_ROOT: Path | None = None

NOT_RUN = "not_run"  # asr_model stored when the audio check stopped the clip before the model

_CONTENT_TYPES = {
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav", "audio/vnd.wave": "wav",
    "audio/mp4": "m4a", "audio/m4a": "m4a", "audio/x-m4a": "m4a", "audio/aac": "m4a",
    "audio/webm": "webm", "video/webm": "webm",
}
_EXTENSIONS = {"wav": "wav", "wave": "wav", "m4a": "m4a", "mp4": "m4a", "webm": "webm"}

_MIC_MESSAGES = {
    MicCheckStatus.OK: "Great, we can hear you!",
    MicCheckStatus.TOO_QUIET: "That was a little quiet. Try speaking a bit louder, or move "
                              "closer to the device.",
    MicCheckStatus.TOO_NOISY: "There is a lot of sound around you. Try a quieter spot, or hold "
                              "the device a little further away.",
    MicCheckStatus.NO_SPEECH: "We didn't hear anything. Let's try again.",
}

_AUDIO_ERRORS = {
    404: _ERROR_DOCS[404],
    409: _ERROR_DOCS[409],
    413: {"description": "detail.code: `file_too_large` or `recording_too_long` (limits in "
                         "assessment_config.json audio.max_upload_bytes / audio.max_seconds)."},
    415: {"description": "detail.code: `unsupported_audio_type` (accepted: wav, m4a, webm) or "
                         "`unreadable_audio`."},
    422: _ERROR_DOCS[422],
    503: {"description": "detail.code `audio_converter_unavailable`: the server cannot convert "
                         "this format right now."},
}


class MicCheckOut(BaseModel):
    status: Literal["ok", "too_quiet", "too_noisy", "no_speech"]
    message: str
    time_to_first_speech_ms: int | None
    speech_duration_ms: int


def _refuse(code: int, name: str, message: str) -> HTTPException:
    return HTTPException(code, {"code": name, "message": message})


def _format(upload: UploadFile, accepted: list[str]) -> str:
    ext = Path(upload.filename or "").suffix.lower().lstrip(".")
    ctype = (upload.content_type or "").split(";")[0].strip().lower()
    fmt = _EXTENSIONS.get(ext) or _CONTENT_TYPES.get(ctype)
    if fmt is None or fmt not in accepted:
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "unsupported_audio_type",
                      f"Send the recording as {', '.join(accepted)}.")
    return fmt


def _save_upload(upload: UploadFile, workdir: Path, fmt: str, max_bytes: int) -> Path:
    dest = workdir / f"upload.{fmt}"
    size = 0
    with dest.open("wb") as out:
        while chunk := upload.file.read(64 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise _refuse(413, "file_too_large",
                              "The recording file is too large.")
            out.write(chunk)
    return dest


def _prepare(src: Path, fmt: str, kind: str, workdir: Path, cfg: Mapping[str, Any]):
    try:
        return prepare_audio(src, fmt, kind, workdir, cfg)
    except AudioTooLong as exc:
        raise _refuse(413, "recording_too_long",
                      f"The recording is longer than {exc.max_s:g} seconds.") from None
    except AudioDecodeError:
        raise _refuse(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "unreadable_audio",
                      "The recording could not be read.") from None
    except ConverterUnavailable:
        raise _refuse(status.HTTP_503_SERVICE_UNAVAILABLE, "audio_converter_unavailable",
                      "This recording format cannot be processed right now; try wav.") from None


def _workdir() -> Path:
    return Path(tempfile.mkdtemp(prefix="eris-audio-", dir=TEMP_ROOT))


def _keep_debug_copy(prepared: PreparedAudio, session_id: int, item_id: int, attempt_no: int,
                     consent_audio: bool) -> None:
    settings = get_settings()
    if not (settings.debug_store_audio and consent_audio) or prepared.converted_path is None:
        return
    settings.debug_audio_dir.mkdir(parents=True, exist_ok=True)
    name = f"session{session_id}_item{item_id}_attempt{attempt_no}.wav"
    shutil.copyfile(prepared.converted_path, settings.debug_audio_dir / name)


def _word_result(prepared: PreparedAudio, target: service.AudioTarget,
                 pipeline: SpeechPipeline) -> service.SpeechResultIn:
    facts = prepared.facts()
    if not prepared.usable:
        return service.SpeechResultIn(
            words=[], speech_duration_ms=float(prepared.speech_duration_ms),
            asr_model=NOT_RUN, pipeline_version=pipeline.pipeline_version,
            noise_flag=prepared.noise_flag, unscorable_reason=prepared.unscorable_reason,
            audio=facts,
        )
    heard = pipeline.hear_word(prepared, target.reference_text)
    speech = to_speech_input(prepared, heard.words)
    return service.SpeechResultIn(
        words=list(speech.words), speech_duration_ms=speech.speech_duration_ms,
        asr_model=pipeline.asr_model, pipeline_version=pipeline.pipeline_version,
        noise_flag=speech.noise_flag, self_corrected=heard.self_corrected,
        error_events=heard.error_events, audio=facts, asr_details=heard.details,
    )


def _passage_result(prepared: PreparedAudio, target: service.AudioTarget,
                    pipeline: SpeechPipeline, cfg: Mapping[str, Any]) -> service.PassageResultIn:
    facts = prepared.facts()
    if not prepared.usable:
        return service.PassageResultIn(
            words_total=0, words_correct=0, wpm=0.0, long_pauses=0,
            asr_model=NOT_RUN, pipeline_version=pipeline.pipeline_version,
            time_to_first_speech_ms=prepared.time_to_first_speech_ms,
            unscorable_reason=str(prepared.unscorable_reason), audio=facts,
        )
    heard = pipeline.hear_passage(prepared, target.reference_text)
    minutes = prepared.speech_duration_ms / 60000
    long_pauses = [p for p in prepared.speech.pauses_ms if p >= cfg["stage4"]["long_pause_ms"]]
    return service.PassageResultIn(
        words_total=heard.words_total, words_correct=heard.words_correct,
        wpm=round(heard.words_correct / minutes, 1) if minutes > 0 else 0.0,
        long_pauses=len(long_pauses), long_pause_total_ms=sum(long_pauses),
        self_correction_count=heard.self_correction_count,
        time_to_first_speech_ms=prepared.time_to_first_speech_ms,
        asr_model=pipeline.asr_model, pipeline_version=pipeline.pipeline_version,
        error_events=heard.error_events, audio=facts, asr_details=heard.details,
    )


@router.post("/{session_id}/audio", response_model=ResponseStored, responses=_AUDIO_ERRORS)
def upload_audio(
    session_id: int,
    db: DB,
    pipeline: Annotated[SpeechPipeline, Depends(get_speech_pipeline)],
    item_id: Annotated[int, Form()],
    kind: Annotated[Literal["word", "passage"], Form()],
    file: Annotated[UploadFile, File(description="The recording: wav, m4a or webm.")],
    attempt_no: Annotated[int, Form(ge=1)] = 1,
    response_time_ms: Annotated[int | None, Form(ge=0)] = None,
) -> ResponseStored:
    """Answer a spoken item (kind=word) or a passage (kind=passage) with a recording. The
    result is the same as POST /responses. A recording that cannot be used is stored as
    unscorable with a reason (status 200), never as a wrong answer."""
    cfg = get_config()
    audio_cfg = cfg["audio"]
    fmt = _format(file, audio_cfg["accepted_formats"])
    workdir = _workdir()
    try:
        src = _save_upload(file, workdir, fmt, int(audio_cfg["max_upload_bytes"][kind]))
        try:
            target = service.audio_target(db, session_id, item_id, attempt_no, kind)
        except service.AssessmentError as exc:
            raise _http_error(db, exc) from None
        db.commit()  # release the session lock while the audio is processed
        if target.stored is not None:
            return stored_out(target.stored)

        prepared = _prepare(src, fmt, kind, workdir, cfg)
        _keep_debug_copy(prepared, session_id, item_id, attempt_no, target.consent_audio)
        if kind == "word":
            body = service.ResponseIn(
                item_id=item_id, attempt_no=attempt_no,
                response_time_ms=(
                    response_time_ms if response_time_ms is not None
                    else prepared.time_to_first_speech_ms
                ),
                speech_result=_word_result(prepared, target, pipeline),
            )
        else:
            body = service.ResponseIn(
                item_id=item_id, attempt_no=attempt_no, response_time_ms=response_time_ms,
                passage_result=_passage_result(prepared, target, pipeline, cfg),
            )
        try:
            stored = service.submit_response(db, session_id, body)
        except service.AssessmentError as exc:
            raise _http_error(db, exc) from None
        db.commit()
        return stored_out(stored)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@router.post("/{session_id}/mic-check", response_model=MicCheckOut, responses=_AUDIO_ERRORS)
def mic_check(
    session_id: int,
    db: DB,
    file: Annotated[UploadFile, File(description="A short test recording: wav, m4a or webm.")],
) -> MicCheckOut:
    """Check a short test recording before the assessment starts. Nothing is stored."""
    cfg = get_config()
    audio_cfg = cfg["audio"]
    fmt = _format(file, audio_cfg["accepted_formats"])
    try:
        service.ensure_open(db, session_id)
    except service.AssessmentError as exc:
        raise _http_error(db, exc) from None
    workdir = _workdir()
    try:
        src = _save_upload(file, workdir, fmt, int(audio_cfg["max_upload_bytes"]["mic_check"]))
        prepared = _prepare(src, fmt, "mic_check", workdir, cfg)
        result = mic_check_status(prepared.check)
        return MicCheckOut(
            status=result.value,
            message=_MIC_MESSAGES[result],
            time_to_first_speech_ms=prepared.time_to_first_speech_ms,
            speech_duration_ms=prepared.speech_duration_ms,
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

