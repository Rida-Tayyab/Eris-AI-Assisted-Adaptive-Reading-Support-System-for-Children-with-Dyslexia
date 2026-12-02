"""Environment settings and a stub loader for assessment_config.json.

All decision thresholds live in assessment_config.json (D1-1); nothing here hard-codes one.
The typed, validated schema for that file is added with the assessment engine; until then
`load_config` returns the parsed JSON as-is.
"""
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "assessment_config.json"


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    """Read assessment_config.json (override the location with ASSESSMENT_CONFIG_PATH)."""
    path = Path(path or os.environ.get("ASSESSMENT_CONFIG_PATH") or DEFAULT_CONFIG_PATH)
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def get_config() -> dict[str, Any]:
    return load_config()


@dataclass(frozen=True)
class Settings:
    database_url: str
    debug_store_audio: bool
    # Browser origins allowed to call the API (CORS): the Expo web dev server by default.
    app_origins: tuple[str, ...]


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


DEFAULT_APP_ORIGINS = "http://localhost:8081,http://127.0.0.1:8081"


def _origins(name: str, default: str) -> tuple[str, ...]:
    """A comma-separated list; spaces and a trailing slash are ignored."""
    raw = os.environ.get(name) or default
    return tuple(o.strip().rstrip("/") for o in raw.split(",") if o.strip())


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris"
        ),
        # Raw audio is never stored unless this is true AND the child's consent_audio is true.
        debug_store_audio=_flag("DEBUG_STORE_AUDIO"),
        app_origins=_origins("ERIS_APP_ORIGINS", DEFAULT_APP_ORIGINS),
    )
