"""SCRUM-147/149: the demo app - the real API plus the storybook page.

create_app() from app.main, unchanged, with demo-only routes added here:

    GET  /demo/               the page (web/index.html)
    GET  /demo/static/{path}  its script, styles and the PASS_001 illustration (web/)
    GET  /demo/segments.json  what the page reads, built by the same build_segments() the
                              terminal demo uses - the page holds no copy of the script
    POST /demo/listen         "Read it yourself" (SCRUM-149): a recorded sentence (WAV) ->
                              the speech-model worker -> candidate_errors -> the real
                              segments route, in-process

The page and the API share one origin, so app.main needs no CORS and holds no demo files,
and the production segments contract stays audio-free: audio only ever reaches this demo
route. Run it through `python -m demo.reading_session --web [--mic]`.
"""
import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.api.reading_sessions import SubmitSegment, submit
from app.db.session import get_db
from app.main import create_app
from demo.reading_session import (
    PASSAGE_LIBRARY_DIR,
    build_segments,
    find_demo_child,
    load_passage,
    not_acted_on_reason,
    pages_for_sentences,
    sentence_tokens,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
ASR_URL_ENV = "DEMO_ASR_URL"  # set by `--web --mic` to the worker's address
# Upload cap for one spoken sentence: 60 s of 16 kHz mono 16-bit audio plus the WAV header.
# A request-size guard for this demo route, not an assessment threshold.
MAX_WAV_BYTES = 60 * 16000 * 2 + 44


# --- the speech-model worker (demo/asr_worker.py) -------------------------------------------


class AsrUnavailable(Exception):
    pass


class AsrRejectedAudio(Exception):
    pass


class AsrClient:
    def __init__(self, base_url: str, timeout: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def assess(self, wav: bytes, reference_text: str, recording_id: str) -> dict[str, Any]:
        request = urllib.request.Request(
            f"{self.base_url}/assess", method="POST",
            data=json.dumps({"reference_text": reference_text, "recording_id": recording_id,
                             "wav_base64": base64.b64encode(wav).decode()}).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            detail = error.read().decode(errors="replace")
            if error.code == 400:
                raise AsrRejectedAudio(detail) from None
            raise AsrUnavailable(f"worker answered {error.code}: {detail}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
            raise AsrUnavailable(str(error)) from None


def get_asr() -> AsrClient | None:
    url = os.environ.get(ASR_URL_ENV)
    return AsrClient(url) if url else None


# --- page data ----------------------------------------------------------------------------


def _segments_by_id() -> dict[str, Any]:
    return {seg.segment_id: seg for seg in build_segments(load_passage())}


def page_payload(db: Session, mic_available: bool = False) -> dict[str, Any]:
    child_id = find_demo_child(db)
    if child_id is None:
        raise HTTPException(status_code=503, detail={
            "code": "demo_not_seeded",
            "message": "No demo child in this database. Start the page with "
                       "`python -m demo.reading_session --web`.",
        })
    passage = load_passage()
    segments = build_segments(passage)
    # SCRUM-145: which page[] each sentence starts on, so the reading view can show that
    # page's own illustration next to its own text instead of one static cover image.
    pages = pages_for_sentences(passage)
    return {
        "child_id": child_id,
        "mic_available": mic_available,
        "passage": {"passage_id": passage["passage_id"], "title": passage["title"],
                    "level": passage["passage_level"]},
        "segments": [
            {
                "number": seg.number,
                "segment_id": seg.segment_id,
                "sentence": seg.sentence,
                "tokens": sentence_tokens(seg.sentence),
                "candidate_errors": seg.candidate_errors,
                # Same reasons the terminal report prints, from the controller's own rules.
                "not_acted_on": [not_acted_on_reason(e) for e in seg.candidate_errors],
                "page_number": page[0] if page else None,
                "image_file": page[1] if page else None,
            }
            for seg, page in zip(segments, pages, strict=True)
        ],
    }


# --- "Read it yourself" ---------------------------------------------------------------------


def _refuse(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def listen(db: Session, asr: AsrClient | None, reading_session_id: int, segment_id: str,
           take: int, wav: bytes) -> dict[str, Any]:
    segment = _segments_by_id().get(segment_id)
    if segment is None:
        raise _refuse(404, "unknown_segment", f"No sentence {segment_id!r} in this passage.")
    if len(wav) > MAX_WAV_BYTES:
        raise _refuse(413, "recording_too_long", "Recordings are limited to 60 seconds.")
    if wav[:4] != b"RIFF" or wav[8:12] != b"WAVE":
        raise _refuse(415, "not_wav", "Send the recording as a 16 kHz mono WAV file.")
    if asr is None:
        raise _refuse(503, "mic_mode_off",
                      "Live mic mode is not running: start with `--web --mic`.")

    # The sentence comes from the passage by segment id - never from the browser.
    mic_segment_id = f"{segment_id}-mic-{take}"
    try:
        heard = asr.assess(wav, segment.sentence, mic_segment_id)
    except AsrRejectedAudio as error:
        raise _refuse(415, "not_wav", f"The speech models could not read it: {error}") from None
    except AsrUnavailable as error:
        raise _refuse(503, "asr_unavailable", f"The speech models are not reachable: {error}") \
            from None
    if heard["status"] == "failed":  # nothing is submitted for a failed analysis
        raise _refuse(422, "asr_failed", "The recording could not be analysed; try again.")

    try:
        body = SubmitSegment(segment_id=mic_segment_id, candidate_errors=heard["candidate_errors"])
    except ValidationError as error:
        raise _refuse(502, "asr_output_rejected",
                      f"The speech models gave errors the API does not accept: {error}") from None
    processed = submit(reading_session_id, body, db)  # the real segments route, in-process
    errors = [e.model_dump(exclude_unset=True) for e in body.candidate_errors]
    return {
        "segment": processed.model_dump(mode="json"),
        "sentence_segment_id": segment_id,
        "candidate_errors": errors,
        "not_acted_on": [not_acted_on_reason(e) for e in errors],
        "transcript": heard.get("transcript"),
        "analysis_status": heard["status"],
    }


def create_demo_app() -> FastAPI:
    app = create_app()

    @app.get("/demo/segments.json", tags=["demo"])
    def demo_segments(db: Annotated[Session, Depends(get_db)],
                      asr: Annotated[AsrClient | None, Depends(get_asr)]) -> dict[str, Any]:
        return page_payload(db, mic_available=asr is not None)

    @app.post("/demo/listen", tags=["demo"])
    async def demo_listen(
        request: Request,
        db: Annotated[Session, Depends(get_db)],
        asr: Annotated[AsrClient | None, Depends(get_asr)],
        reading_session_id: Annotated[int, Query()],
        segment_id: Annotated[str, Query(min_length=1, max_length=64)],
        take: Annotated[int, Query(ge=1, le=99)] = 1,
    ) -> dict[str, Any]:
        wav = await request.body()  # the WAV is the raw body; held in memory, never stored
        return await run_in_threadpool(listen, db, asr, reading_session_id, segment_id, take, wav)

    @app.get("/demo/", include_in_schema=False)
    def demo_page() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    # SCRUM-145: the real per-page illustrations built by SCRUM-142/143, so segments.json's
    # "image_file" (e.g. "images/PASS_001/page_01.png", relative to passage_library/) can be
    # fetched by the page as "passage-library/images/PASS_001/page_01.png". Mounted under its
    # own path, not nested under /demo/static, so it can never be shadowed by that mount
    # (Starlette dispatches to the first route whose prefix matches, with no fallthrough on
    # a 404 from inside it - a nested path here would never be reached).
    app.mount("/demo/passage-library", StaticFiles(directory=PASSAGE_LIBRARY_DIR),
              name="demo-passage-library")
    app.mount("/demo/static", StaticFiles(directory=WEB_DIR), name="demo-static")
    return app


app = create_demo_app()
