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
DEFAULT_DEBUG_AUDIO_DIR = Path(__file__).resolve().parents[2] / "recordings" / "debug_audio"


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
    # Where a debug copy of a recording goes (only with DEBUG_STORE_AUDIO and consent_audio).
    # The default is under recordings/, which .gitignore keeps out of the repository.
    debug_audio_dir: Path = DEFAULT_DEBUG_AUDIO_DIR
    # Speech recognition (D3-2): fake | real, and which asr_backend.models entry (None: the
    # config's default_model). ASR_FAKE_RESULTS: a JSON file of scripted results for fake.
    asr_backend: str = "fake"
    asr_model: str | None = None
    asr_fake_results: Path | None = None


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes"}


def get_settings() -> Settings:
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris"
        ),
        # Raw audio is never stored unless this is true AND the child's consent_audio is true.
        debug_store_audio=_flag("DEBUG_STORE_AUDIO"),
        debug_audio_dir=Path(
            os.environ.get("DEBUG_AUDIO_DIR", "").strip() or DEFAULT_DEBUG_AUDIO_DIR
        ),
        asr_backend=os.environ.get("ASR_BACKEND", "").strip() or "fake",
        asr_model=os.environ.get("ASR_MODEL", "").strip() or None,
        asr_fake_results=(
            Path(os.environ["ASR_FAKE_RESULTS"]) if os.environ.get("ASR_FAKE_RESULTS") else None
        ),
    )
