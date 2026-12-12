from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.admin_trace import router as admin_trace_router
from app.api.children import router as children_router
from app.api.reading_sessions import router as reading_sessions_router
from app.api.session_listen import router as session_listen_router
from app.api.sessions import router as assessment_sessions_router
from app.assessment.sound_clips import SOUND_CLIPS, SOUNDS_URL
from app.config import get_settings
from app.reading.passages import IMAGES_URL, PASSAGE_IMAGES, start_warming


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # The passages' word phones take seconds each to look up the first time: do it in the
    # background now, not in a child's first GET /reading-sessions/{id}/passage (SCRUM-186).
    if get_settings().warm_passage_phones:
        start_warming()
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Eris Assessment API", version="0.1.0", lifespan=lifespan)
    # A browser only lets the app read replies from origins listed in ERIS_APP_ORIGINS.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(get_settings().app_origins),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(assessment_sessions_router)
    app.include_router(session_listen_router)
    app.include_router(reading_sessions_router)
    app.include_router(children_router)
    # The session inspector (RS-4) for researchers exists only when asked for.
    if get_settings().admin_trace:
        app.include_router(admin_trace_router)
    # The story pages' pictures, shown above each sentence of a reading session (SCRUM-186).
    app.mount(IMAGES_URL, StaticFiles(directory=PASSAGE_IMAGES), name="passage-images")
    # The recorded sounds 1A plays (prompt.audio.clips), one short clip per sound.
    app.mount(SOUNDS_URL, StaticFiles(directory=SOUND_CLIPS), name="item-sounds")

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
