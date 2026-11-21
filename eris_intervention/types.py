"""eris_intervention/types.py - the adaptive engine's memory of one learner.

SCRUM-62: minimal learner state for the MVP vertical slice. Deliberately excludes:
  - reading-level/band info - that's the real assessment contract (SCRUM-107); the two
    get reconciled once the real assessment backend exists, not guessed at here.
  - severity/smoothing logic (SCRUM-63/64) - error_profile holds raw counts only, for now.
  - progression rules (SCRUM-65).
All of those are deferred on purpose until after the vertical slice proves the loop closes.
"""
from typing import Dict, List, Optional, TypedDict


class InterventionRecord(TypedDict):
    error_type: str
    intervention_id: str
    reward: Optional[float]   # None until the recovery window has been measured


class LearnerState(TypedDict):
    skill_profile: Dict[str, float]    # 0.0-1.0 per skill; static for now (SCRUM-63 adds updates)
    error_profile: Dict[str, int]      # raw counts per error type (SCRUM-64 adds severity)
    intervention_history: List[InterventionRecord]


# The four skills from the proposal's skill profile.
DEFAULT_SKILLS = ("letter_sound", "sight_word", "nonword_decoding", "blending")

# All six error types from the proposal's error profile (§5.1.3) - whole_word_guessing
# was missing from the earlier draft's example and is restored here.
DEFAULT_ERROR_TYPES = (
    "phonological_substitution",
    "visual_reversal",
    "whole_word_guessing",
    "hesitation",
    "repetition",
    "omission",
)


def new_learner_state() -> LearnerState:
    """Create a fresh, empty learner state - no skill/error evidence, no history yet."""
    return {
        "skill_profile": {skill: 0.5 for skill in DEFAULT_SKILLS},
        "error_profile": {err: 0 for err in DEFAULT_ERROR_TYPES},
        "intervention_history": [],
    }
