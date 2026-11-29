from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.api.audio import router as assessment_audio_router
from app.api.reading_sessions import router as reading_sessions_router
from app.api.sessions import router as assessment_sessions_router
from app.config import get_config, get_settings
from app.speech.asr import make_asr_backend


def create_app() -> FastAPI:
    # Built here, so an unknown ASR_BACKEND or ASR_MODEL stops the app at startup with a clear
    # error. A real model is loaded once, when the app starts serving (lifespan below).
    settings = get_settings()
    backend = make_asr_backend(
        settings.asr_backend, settings.asr_model, get_config()["asr_backend"],
        fake_results=settings.asr_fake_results,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        load = getattr(backend, "load", None)
        if load is not None:
            await run_in_threadpool(load)
        yield

    app = FastAPI(title="Eris Assessment API", version="0.1.0", lifespan=lifespan)
    app.state.asr_backend = backend
    app.include_router(assessment_sessions_router)
    app.include_router(assessment_audio_router)
    app.include_router(reading_sessions_router)

    @app.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
