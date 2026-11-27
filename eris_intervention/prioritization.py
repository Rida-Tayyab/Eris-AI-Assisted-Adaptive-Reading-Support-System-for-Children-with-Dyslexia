"""eris_intervention/prioritization.py - SCRUM-69: rank competing error types in a segment.

Implements docs/intervention-prioritization.md (SCRUM-68). Pure functions only - the
controller (session_bridge.py) gathers the per-segment evidence and applies the cap (R1).

PROVISIONAL: ERROR_TYPE_SKILLS (R4) and the default weights are starting points pending
pedagogical sign-off under SCRUM-128, not validated values.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .evidence_priors import initial_estimate_for
from .types import DEFAULT_ERROR_TYPES, DEFAULT_SKILLS

# R4 (provisional, SCRUM-128): which tracked skills each error type reflects. An empty
# tuple means no tracked skill fits, so skill_weakness is the neutral 0.5.
ERROR_TYPE_SKILLS: dict[str, tuple[str, ...]] = {
    "phonological_substitution": ("letter_sound", "blending"),
    "visual_reversal": ("letter_sound",),
    "whole_word_guessing": ("nonword_decoding",),
    "omission": (),
    "repetition": (),
    "hesitation": ("sight_word",),
}

# R3: reliability part of the score.
RELIABILITY_SCORE: dict[str, float] = {"high": 1.0, "medium": 0.5, "candidate": 0.25, "low": 0.0}

PRIORITY_COMPONENTS = ("skill_weakness", "session_evidence", "reliability", "severity")

# R3: detections in one segment beyond this many add nothing more to session_evidence.
_DETECTION_CAP = 3
# R5: scores and expected benefit are compared at this precision.
_TIE_PRECISION = 6


def validate_max_interventions(cap: int) -> int:
    """R1 cap: an int >= 1. 0 would silently switch interventions off, so it is rejected -
    use DISABLED_ERROR_TYPES / min_reliability to do that deliberately."""
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        raise ValueError(f"max_interventions_per_segment must be an int >= 1, got {cap!r}")
    return cap


def validate_priority_weights(weights: Mapping[str, float]) -> dict[str, float]:
    """Exactly the four PRIORITY_COMPONENTS, each a number >= 0, at least one > 0.
    Raises ValueError otherwise - a bad weight table must not silently rank by nothing."""
    if set(weights) != set(PRIORITY_COMPONENTS):
        raise ValueError(
            f"priority_weights must have exactly {PRIORITY_COMPONENTS}, got {sorted(weights)}"
        )
    clean = {}
    for name in PRIORITY_COMPONENTS:
        value = weights[name]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValueError(f"priority_weights.{name} must be a number >= 0, got {value!r}")
        clean[name] = float(value)
    if sum(clean.values()) <= 0:
        raise ValueError("priority_weights: at least one weight must be > 0")
    return clean


@dataclass(frozen=True)
class ErrorTypeEvidence:
    """What one segment says about one competing error type."""
    error_type: str
    detections: int               # detections at or above min_reliability in this segment
    best_reliability: str         # best reliability among those detections
    earlier_segment_share: float  # share of EARLIER segments this session with a reliable
                                  # detection of this type (0.0 on the first segment)


def skill_weakness(error_type: str, skill_profile: Mapping[str, float]) -> float:
    skills = ERROR_TYPE_SKILLS.get(error_type, ())
    if not skills:
        return 0.5
    return 1.0 - sum(skill_profile[s] for s in skills) / len(skills)


def session_evidence(evidence: ErrorTypeEvidence) -> float:
    return (0.5 * evidence.earlier_segment_share
            + 0.5 * min(evidence.detections, _DETECTION_CAP) / _DETECTION_CAP)


def priority_score(
    evidence: ErrorTypeEvidence,
    skill_profile: Mapping[str, float],
    weights: Mapping[str, float],
    severity: float | None = None,
) -> float:
    """R3: weighted mean of the four parts, in [0, 1]. severity is required (not assumed
    0) whenever its weight is above 0 - it comes from SCRUM-64."""
    weights = validate_priority_weights(weights)
    if weights["severity"] > 0 and severity is None:
        raise ValueError(
            f"priority_weights.severity is {weights['severity']} but no severity value is "
            f"available for {evidence.error_type!r} (SCRUM-64)"
        )
    parts = {
        "skill_weakness": skill_weakness(evidence.error_type, skill_profile),
        "session_evidence": session_evidence(evidence),
        "reliability": RELIABILITY_SCORE[evidence.best_reliability],
        "severity": severity if severity is not None else 0.0,
    }
    return sum(weights[k] * parts[k] for k in PRIORITY_COMPONENTS) / sum(weights.values())


def expected_benefit(
    error_type: str, candidates: Sequence[str], learner_matrix: Mapping[str, Mapping[str, float]],
) -> float:
    """R5 tie-break: best current estimate among the usable interventions, with the same
    missing-cell fallback as the selector (initial_estimate_for)."""
    estimates = learner_matrix.get(error_type, {})
    return max(estimates.get(c, initial_estimate_for(error_type, c)) for c in candidates)


def rank_error_types(
    evidence: Sequence[ErrorTypeEvidence],
    *,
    candidates_by_type: Mapping[str, Sequence[str]],
    skill_profile: Mapping[str, float],
    learner_matrix: Mapping[str, Mapping[str, float]],
    weights: Mapping[str, float],
    severity_by_type: Mapping[str, float] | None = None,
) -> list[str]:
    """Competing error types, highest priority first. An error type with no usable
    interventions in candidates_by_type does not compete (R2) and is left out."""
    severity_by_type = severity_by_type or {}
    order = {et: i for i, et in enumerate(DEFAULT_ERROR_TYPES)}
    keyed = []
    for ev in evidence:
        candidates = candidates_by_type.get(ev.error_type) or ()
        if not candidates:
            continue
        score = priority_score(ev, skill_profile, weights, severity_by_type.get(ev.error_type))
        benefit = expected_benefit(ev.error_type, candidates, learner_matrix)
        keyed.append((
            -round(score, _TIE_PRECISION),
            -round(benefit, _TIE_PRECISION),
            order.get(ev.error_type, len(order)),
            ev.error_type,  # final deterministic key for types outside DEFAULT_ERROR_TYPES
        ))
    return [k[-1] for k in sorted(keyed)]


# Import-time checks (raise, not assert, so `python -O` cannot skip them).
if set(ERROR_TYPE_SKILLS) != set(DEFAULT_ERROR_TYPES):
    raise ValueError("ERROR_TYPE_SKILLS (R4) must cover exactly the six error types")
if not all(set(s) <= set(DEFAULT_SKILLS) for s in ERROR_TYPE_SKILLS.values()):
    raise ValueError("ERROR_TYPE_SKILLS (R4) names a skill not in DEFAULT_SKILLS")
