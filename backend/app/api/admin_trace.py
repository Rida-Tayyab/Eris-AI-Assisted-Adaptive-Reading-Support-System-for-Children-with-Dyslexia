"""The session inspector (RS-4): a read-only view of how the adaptive loop chose in a reading
session, for researchers and demos. Not part of the child's app.

Only mounted when ERIS_ADMIN_TRACE is on (app/main.py); otherwise these paths do not exist. It
has no login yet (the ticket says none is needed), so the flag is the gate: switch it on for a
demo on a trusted machine, never on a server children's devices can reach. The routes are left
out of the OpenAPI schema, so the app's generated client never sees them.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.interventions.trace import build_trace, list_sessions
from app.interventions.trace_page import render_session_list, render_trace

router = APIRouter(prefix="/admin", include_in_schema=False)
DB = Annotated[Session, Depends(get_db)]

# Nothing here should be kept, indexed or run as a script.
_HEADERS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
}


def _html(page: str) -> HTMLResponse:
    return HTMLResponse(page, headers=_HEADERS)


def _trace_or_404(db: Session, reading_session_id: int) -> dict:
    trace = build_trace(db, reading_session_id)
    if trace is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reading session not found.")
    return trace


@router.get("/reading-sessions")
def sessions(db: DB) -> Response:
    return _html(render_session_list(list_sessions(db)))


@router.get("/reading-sessions/{reading_session_id}/trace")
def trace_page(reading_session_id: int, db: DB) -> Response:
    return _html(render_trace(_trace_or_404(db, reading_session_id)))


@router.get("/reading-sessions/{reading_session_id}/trace.json")
def trace_json(reading_session_id: int, db: DB) -> Response:
    return JSONResponse(_trace_or_404(db, reading_session_id), headers=_HEADERS)
