from fastapi import FastAPI

from app.api.audio import router as assessment_audio_router
from app.api.reading_sessions import router as reading_sessions_router
from app.api.sessions import router as assessment_sessions_router


def create_app() -> FastAPI:
    app = FastAPI(title="Eris Assessment API", version="0.1.0")
    app.include_router(assessment_sessions_router)
    app.include_router(assessment_audio_router)
    app.include_router(reading_sessions_router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
