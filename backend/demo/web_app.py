"""SCRUM-147/149: the demo app - the real API plus the storybook page.

create_app() from app.main, unchanged, with demo-only routes added here:

    GET  /demo/               the page (web/index.html)
    GET  /demo/static/{path}  its script, styles and the PASS_001 illustration (web/)
    GET  /demo/segments.json  what the page reads, built by the same build_segments() the
                              terminal demo uses - the page holds no copy of the script
    POST /demo/listen         "Read it yourself" (SCRUM-149): a recorded sentence (WAV) ->
                              the speech-model worker -> candidate_errors -> the real
                              segments route, in-process

The page and the API share one origin, so the page needs no CORS and app.main holds none of its
files.
/demo/listen takes the sentence from the passage by segment id, never from the browser; the
production route for recorded segments (SCRUM-150) is /reading-sessions/{id}/segments/listen,
which takes it from the client. Both reach the worker through app/speech/client.py. Run it
through `python -m demo.reading_session --web [--mic]`.
"""
import functools
import mimetypes
import os
import threading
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
from app.speech.client import AsrClient, AsrRejectedAudio, AsrUnavailable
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
# StaticFiles takes content types from the OS table, which on Windows has no .webp: register it,
# so the illustration is served as an image on every machine (and the tests agree everywhere).
mimetypes.add_type("image/webp", ".webp")
ASR_URL_ENV = "DEMO_ASR_URL"  # set by `--web --mic` to the worker's address
# Upload cap for one spoken sentence: 60 s of 16 kHz mono 16-bit audio plus the WAV header.
# A request-size guard for this demo route, not an assessment threshold.
MAX_WAV_BYTES = 60 * 16000 * 2 + 44


# --- the speech-model worker (app/speech/worker.py, via app/speech/client.py) ---------------


def get_asr() -> AsrClient | None:
    url = os.environ.get(ASR_URL_ENV)
    return AsrClient(url) if url else None


# --- page data ----------------------------------------------------------------------------


def _segments_by_id() -> dict[str, Any]:
    return {seg.segment_id: seg for seg in build_segments(load_passage())}


@functools.lru_cache(maxsize=4096)
def word_phones(word: str) -> tuple[str, ...] | None:
    """The word's phones exactly as the speech pipeline expects them (eris/phone_branch.py:
    eSpeak NG, canonicalised, then refined), so a word cue can find the words that hold the
    sound a phonological error was about. None when eSpeak NG is not installed: the page then
    falls back to showing the cue on its own."""
    try:
        from eris import classifier, utils
        return tuple(classifier.refine_reference_phones(utils.espeak_word_phones(word)))
    except (OSError, ImportError):  # no espeak-ng binary (FileNotFoundError) or no eris
        return None


WARM_PHONES_ENV = "DEMO_WARM_PHONES"  # set by the reading-session script (demo_server)


def _warm_phones() -> None:
    """Look every word of the passage up once, so the page's first segments.json does not
    wait on eSpeak NG (one process per word: seconds for a whole passage)."""
    for seg in build_segments(load_passage()):
        page_tokens(seg.sentence)


def page_tokens(sentence: str) -> list[dict[str, Any]]:
    """sentence_tokens(), with each word's phones (None for the text between words)."""
    return [{**token, "phones": None if token["word_index"] is None
             else (list(p) if (p := word_phones(token["text"])) is not None else None)}
            for token in sentence_tokens(sentence)]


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
                # Each word with its phones, for putting a word cue on words with the sound
                # the child got wrong (supports.js).
                "tokens": page_tokens(seg.sentence),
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
    if os.environ.get(WARM_PHONES_ENV) == "1":  # in the background: the server is up at once
        threading.Thread(target=_warm_phones, name="warm-phones", daemon=True).start()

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
