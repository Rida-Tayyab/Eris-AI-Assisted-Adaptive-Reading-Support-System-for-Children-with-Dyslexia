"""SCRUM-147: the demo app - the real API plus the storybook page.

create_app() from app.main, unchanged, with three demo-only routes added here:

    GET /demo/               the page (web/index.html)
    GET /demo/static/{path}  its script, styles and the PASS_001 illustration (web/)
    GET /demo/segments.json  what the page reads, built by the same build_segments() the
                             terminal demo uses - the page holds no copy of the script

The page and the API share one origin, so app.main needs no CORS and holds no demo files.
Run it through `python -m demo.reading_session --web` (wipes and seeds eris_demo first).
"""
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.main import create_app
from demo.reading_session import (
    build_segments,
    find_demo_child,
    load_passage,
    not_acted_on_reason,
    sentence_tokens,
)

WEB_DIR = Path(__file__).resolve().parent / "web"


def page_payload(db: Session) -> dict[str, Any]:
    child_id = find_demo_child(db)
    if child_id is None:
        raise HTTPException(status_code=503, detail={
            "code": "demo_not_seeded",
            "message": "No demo child in this database. Start the page with "
                       "`python -m demo.reading_session --web`.",
        })
    passage = load_passage()
    return {
        "child_id": child_id,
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
            }
            for seg in build_segments(passage)
        ],
    }


def create_demo_app() -> FastAPI:
    app = create_app()

    @app.get("/demo/segments.json", tags=["demo"])
    def demo_segments(db: Session = Depends(get_db)) -> dict[str, Any]:
        return page_payload(db)

    @app.get("/demo/", include_in_schema=False)
    def demo_page() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    app.mount("/demo/static", StaticFiles(directory=WEB_DIR), name="demo-static")
    return app


app = create_demo_app()
