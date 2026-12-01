from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.reading_sessions import router as reading_sessions_router
from app.api.sessions import router as assessment_sessions_router

# The Expo web dev server (mobile/). A browser only lets the app read replies if listed here.
APP_ORIGINS = ["http://localhost:8081"]


def create_app() -> FastAPI:
    app = FastAPI(title="Eris Assessment API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware, allow_origins=APP_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )
    app.include_router(assessment_sessions_router)
    app.include_router(reading_sessions_router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
