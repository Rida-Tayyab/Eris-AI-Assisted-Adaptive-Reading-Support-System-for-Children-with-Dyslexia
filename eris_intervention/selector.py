"""eris_intervention/selector.py - SCRUM-103: epsilon-greedy intervention selector.

Given one detected error_type and one learner's effectiveness matrix, picks which eligible
intervention to try next. This is deliberately the simplest possible bandit policy for the
vertical slice - a clean swap-in point for Thompson Sampling / LinUCB later (Phase 5
upgrade) without touching anything else in the detect -> select -> observe -> learn loop.
"""
import random
from typing import List, Optional

from .candidates import generate_candidates

DEFAULT_EPSILON = 0.2  # 20% of the time, explore a random eligible intervention instead of
                        # the current best estimate - tune down as real data accumulates


def select_intervention(
    error_type: str,
    learner_matrix,
    epsilon: float = DEFAULT_EPSILON,
    rng: Optional[random.Random] = None,
    candidates: Optional[List[str]] = None,
) -> Optional[str]:
    """Returns an intervention_id, or None if nothing is eligible for this error_type.
    
    Args:
        error_type: The type of error detected
        learner_matrix: The Q-value matrix for this learner
        epsilon: Exploration rate (default 0.2)
        rng: Optional random number generator for testing
        candidates: Optional list of intervention ids to select from. When provided,
                   uses this list instead of calling generate_candidates(error_type).
                   This allows callers to restrict the selection pool (e.g. excluding
                   certain interventions for duration-tiered hesitation). When None,
                   behaves exactly as before - all existing call sites keep working.
    
    generate_candidates() already handles the 'no eligible intervention' case by returning
    an empty list - callers here must handle a None return (e.g. fall back to showing no
    intervention), not treat it as an error."""
    rng = rng or random
    
    if candidates is None:
        candidates = generate_candidates(error_type)
    
    if not candidates:
        return None

    if rng.random() < epsilon:
        return rng.choice(candidates)

    # Exploit: highest current estimate among eligible candidates for this error_type.
    # Ties are broken randomly, not by dict/insertion order - otherwise one candidate
    # would win every tie forever just because it happens to come first, which silently
    # defeats exploration before any real data distinguishes the options.
    estimates = learner_matrix.get(error_type, {})
    best_value = max(estimates.get(c, 0.0) for c in candidates)
    best_candidates = [c for c in candidates if estimates.get(c, 0.0) == best_value]
    return rng.choice(best_candidates)
