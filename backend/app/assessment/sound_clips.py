"""Recorded sound clips for 1A (listen to the sounds, then say the word).

A browser voice cannot say a single sound cleanly ("mmm... aah... nnn" comes out garbled), so each
sound a 1A item plays is a short recording: SOUND_CLIPS/<sound>.wav, for example "m.wav". The app
gets them from SOUNDS_URL (mounted in app/main.py) and plays them in order. Seed validation
refuses a 1A item whose sounds have no recording, so a served item always has its clips.
"""
from collections.abc import Iterable
from pathlib import Path

SOUND_CLIPS = Path(__file__).resolve().parents[1] / "seed" / "content" / "sounds"
SOUNDS_URL = "/item-sounds"
CLIP_SUFFIX = ".wav"


def clip_url(sound: str) -> str:
    """Where the app gets a sound's recording: "m" -> "/item-sounds/m.wav"."""
    return f"{SOUNDS_URL}/{sound}{CLIP_SUFFIX}"


def missing_clips(sounds: Iterable[str], directory: Path | None = None) -> list[str]:
    """The sounds that have no recording, in the order given."""
    folder = SOUND_CLIPS if directory is None else directory
    return [s for s in sounds if not (folder / f"{s}{CLIP_SUFFIX}").is_file()]
