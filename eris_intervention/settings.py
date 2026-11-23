"""eris_intervention/settings.py - intervention decision thresholds from
backend/assessment_config.json (the "intervention" section).

CLAUDE.md: "All decision thresholds live in assessment_config.json; never hard-code them."
Missing keys or invalid values raise instead of falling back to defaults.
"""
from __future__ import annotations

from typing import Any

from eris.assessment_config import load_assessment_config

from .prioritization import validate_max_interventions, validate_priority_weights


def intervention_settings(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """The validated "intervention" section: max_interventions_per_segment (SCRUM-68 R1)
    and priority_weights (R3)."""
    config = load_assessment_config() if config is None else config
    section = config["intervention"]
    return {
        "max_interventions_per_segment": validate_max_interventions(
            section["max_interventions_per_segment"]
        ),
        "priority_weights": validate_priority_weights(section["priority_weights"]),
    }
