"""eris_intervention/types.py - the adaptive engine's memory of one learner.

SCRUM-62: minimal learner state for the MVP vertical slice. Deliberately excludes:
  - reading-level/band info - that's the real assessment contract (SCRUM-107); the two
    get reconciled once the real assessment backend exists, not guessed at here.
  - severity/smoothing logic (SCRUM-63/64) - error_profile holds raw counts only, for now.
  - progression rules (SCRUM-65).
All of those are deferred on purpose until after the vertical slice proves the loop closes.
"""
from typing import Dict, List, Optional, TypedDict

# InterventionRecord["outcome"] - where this record is in its life cycle, so "still waiting"
# and "will never be scored" are explicit and queryable instead of both being reward=None.
OUTCOME_PENDING = "pending"              # shown; recovery window still open
OUTCOME_RESOLVED = "resolved"            # scored: reward is 0.0 (recurred) or 1.0 (recovered)
OUTCOME_INCONCLUSIVE = "inconclusive"    # error reappeared only below min_reliability - unscored
OUTCOME_SESSION_ENDED = "session_ended"  # session ended before the window closed - unscored
UNRESOLVED_OUTCOMES = (OUTCOME_INCONCLUSIVE, OUTCOME_SESSION_ENDED)


class InterventionRecord(TypedDict):
    error_type: str
    intervention_id: str
    reward: Optional[float]   # set only when outcome == "resolved"; None otherwise
    outcome: str              # one of the OUTCOME_* values above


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


# Selection policy (EVAL-1). "adaptive": epsilon-greedy over the learner's own estimates.
# "fixed": the evaluation baseline - always the top-ranked eligible intervention from the static
# evidence table, and no per-learner estimate is ever updated.
POLICY_ADAPTIVE = "adaptive"
POLICY_FIXED = "fixed"
POLICIES = (POLICY_ADAPTIVE, POLICY_FIXED)


def validate_policy(policy: str) -> str:
    if policy not in POLICIES:
        raise ValueError(f"policy must be one of {POLICIES}, got {policy!r}")
    return policy
