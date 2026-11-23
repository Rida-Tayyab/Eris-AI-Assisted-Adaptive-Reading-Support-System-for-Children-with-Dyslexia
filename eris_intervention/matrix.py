"""eris_intervention/matrix.py - SCRUM-66 (shared matrix) and SCRUM-67 (personalized matrix).

The "matrix" is a dict of dicts: matrix[error_type][intervention_id] -> float effectiveness
estimate (0-1). Only (error_type, intervention_id) pairs that are pedagogically eligible get
an entry - no meaningless cells for combinations that could never be selected anyway.

SCRUM-66: the SHARED matrix is one global, literature-informed starting point - same for every
learner, never mutated after creation.
SCRUM-67: each learner gets an independent COPY of the shared matrix. Updating one learner's
copy must never touch another learner's copy or the shared matrix - this independence is the
foundation of personalization, and it's exactly what the test in tests/test_matrix.py checks.
"""
from copy import deepcopy
from typing import Dict

from .eligibility import ELIGIBLE_INTERVENTIONS
from .evidence_priors import DEFAULT_ESTIMATE, initial_estimate_for

EffectivenessMatrix = Dict[str, Dict[str, float]]

# Flat starting value for use_evidence_priors=False. Same value as the neutral default for
# pairs the evidence table doesn't cover (e.g. every "omission" intervention right now) -
# defined once, in evidence_priors.py.
DEFAULT_INITIAL_ESTIMATE = DEFAULT_ESTIMATE


def build_shared_matrix(
    initial_estimate: float = DEFAULT_INITIAL_ESTIMATE,
    use_evidence_priors: bool = True,
) -> EffectivenessMatrix:
    """SCRUM-66: the one global matrix every new learner starts from. Treat as read-only
    after creation - only ever read from to seed new learner-specific copies, never
    written to.

    use_evidence_priors=True (default): seed each cell from evidence_priors.py - the
    team's literature review ("Intervention Evidence Table"), so e.g. phonological
    substitution's rank-1 pick (phoneme_audio_cue, 0.70) starts above its rank-2 pick
    (syllable_highlight, 0.55), instead of both starting flat and indistinguishable.
    use_evidence_priors=False: flat `initial_estimate` everywhere (the old behavior) -
    useful for an ablation ("does the prior even matter") or a quick sanity check."""
    matrix: EffectivenessMatrix = {}
    for error_type, interventions in ELIGIBLE_INTERVENTIONS.items():
        matrix[error_type] = {}
        for intervention_id in interventions:
            if use_evidence_priors:
                matrix[error_type][intervention_id] = initial_estimate_for(error_type, intervention_id)
            else:
                matrix[error_type][intervention_id] = initial_estimate
    return matrix


def new_learner_matrix(shared_matrix: EffectivenessMatrix) -> EffectivenessMatrix:
    """SCRUM-67: an independent deep copy for one learner. deepcopy matters here specifically -
    a shallow copy (dict(shared_matrix) or {**shared_matrix}) would still share the INNER
    per-intervention dicts across learners, so updating one learner's estimate would silently
    corrupt every other learner's matrix and the shared matrix too."""
    return deepcopy(shared_matrix)
