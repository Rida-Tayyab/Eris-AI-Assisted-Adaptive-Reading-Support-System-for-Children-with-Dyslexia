from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.reading_sessions import router as reading_sessions_router
from app.api.session_listen import router as session_listen_router
from app.api.sessions import router as assessment_sessions_router
from app.config import get_settings


def create_app() -> FastAPI:
    app = FastAPI(title="Eris Assessment API", version="0.1.0")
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

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
