"""eris/assessment_config.py - read decision flags for the research pipeline from the
project's single source of truth, backend/assessment_config.json (CLAUDE.md: "All decision
thresholds live in assessment_config.json; never hard-code them").

Standard library only, so importing it stays light (see eris/__init__.py). Uses the same
ASSESSMENT_CONFIG_PATH override as backend/app/config.py. A missing key or wrongly typed
value raises instead of silently falling back to a default.
"""
from __future__ import annotations  # modern annotations stay valid on setup.py's Python 3.8+

import json
import os
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parent.parent / "backend" / "assessment_config.json"
)


def load_assessment_config(path: str | Path | None = None) -> dict[str, Any]:
    """Read assessment_config.json (override the location with ASSESSMENT_CONFIG_PATH)."""
    path = Path(path or os.environ.get("ASSESSMENT_CONFIG_PATH") or DEFAULT_CONFIG_PATH)
    return json.loads(path.read_text(encoding="utf-8"))


def flap_tolerance_enabled(config: dict[str, Any] | None = None) -> bool:
    """error_signals.enable_flap_tolerance - whether the phone classifier tolerates t<->d
    in intervocalic (flap) context. See eris/classifier.py CONSONANT_LENITIONS."""
    config = load_assessment_config() if config is None else config
    value = config["error_signals"]["enable_flap_tolerance"]
    if not isinstance(value, bool):
        raise TypeError(
            f"error_signals.enable_flap_tolerance must be true or false, got {value!r}"
        )
    return value


def guessing_min_distinct_wrong_words(config: dict[str, Any] | None = None) -> int:
    """guessing.min_distinct_wrong_words - this many different wrong words before an answer is
    whole-word guessing, fewer is a self-correction (ASM-2, ASM-5)."""
    config = load_assessment_config() if config is None else config
    value = config["guessing"]["min_distinct_wrong_words"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise TypeError(
            f"guessing.min_distinct_wrong_words must be a whole number of at least 1, got {value!r}"
        )
    return value


def letter_sound_rule(config: dict[str, Any] | None = None) -> tuple[frozenset[str], int, int]:
    """letter_sound.vowels_around_sound, max_vowels_before_sound and max_vowels_after_sound - the
    vowels a 1C answer may have around the letter's sound ("em", "tee", "tuh"), and how many on
    each side. Any other sound makes it wrong (see eris.letter_sounds.heard_the_sound)."""
    config = load_assessment_config() if config is None else config
    rule = config["letter_sound"]
    vowels = rule["vowels_around_sound"]
    if not isinstance(vowels, list) or not all(isinstance(v, str) and v for v in vowels):
        raise TypeError(
            f"letter_sound.vowels_around_sound must be a list of phones, got {vowels!r}"
        )
    counts = []
    for key in ("max_vowels_before_sound", "max_vowels_after_sound"):
        most = rule[key]
        if isinstance(most, bool) or not isinstance(most, int) or most < 0:
            raise TypeError(f"letter_sound.{key} must be a whole number of at least 0, got {most!r}")
        counts.append(most)
    return frozenset(vowels), counts[0], counts[1]
