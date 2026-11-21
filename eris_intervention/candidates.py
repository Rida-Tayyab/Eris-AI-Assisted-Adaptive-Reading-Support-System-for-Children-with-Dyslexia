"""eris_intervention/candidates.py - SCRUM-73/74: candidate generation + eligibility filter.

Thin wrapper around eligibility.eligible_interventions_for(). The real content of SCRUM-73/74
(learner-context conditions, exclusion rules) can extend this later; what matters for the MVP
is that an empty result is handled explicitly, not silently ignored.
"""
from typing import List

from .eligibility import eligible_interventions_for


def generate_candidates(error_type: str) -> List[str]:
    """Returns the eligible intervention ids for one error type. An empty list means
    'no intervention is eligible for this error type' - the selector must handle that
    without crashing (e.g. by returning None rather than erroring)."""
    return eligible_interventions_for(error_type)
