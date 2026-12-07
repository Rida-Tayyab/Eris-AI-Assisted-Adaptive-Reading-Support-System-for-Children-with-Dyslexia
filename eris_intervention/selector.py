"""eris_intervention/selector.py - SCRUM-103: epsilon-greedy intervention selector.

Given one detected error_type and one learner's effectiveness matrix, picks which eligible
intervention to try next. This is deliberately the simplest possible bandit policy for the
vertical slice - a clean swap-in point for Thompson Sampling / LinUCB later (Phase 5
upgrade) without touching anything else in the detect -> select -> observe -> learn loop.
"""
import random
from typing import List, Optional

from .candidates import generate_candidates
from .evidence_priors import EVIDENCE_PRIORS, initial_estimate_for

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
    # A candidate with no cell in this learner's matrix (e.g. a matrix saved before that
    # intervention became eligible) is ranked at initial_estimate_for() - the value a
    # brand-new learner's matrix would have started that cell at (its evidence prior, or
    # the neutral DEFAULT_ESTIMATE if the evidence table has no row for it). The engine
    # uses the same fallback, so a stale matrix behaves exactly like a fresh one.
    estimates = learner_matrix.get(error_type, {})

    def estimate(c):
        return estimates.get(c, initial_estimate_for(error_type, c))

    best_value = max(estimate(c) for c in candidates)
    best_candidates = [c for c in candidates if estimate(c) == best_value]
    return rng.choice(best_candidates)


def select_fixed_intervention(
    error_type: str, candidates: Optional[List[str]] = None,
) -> Optional[str]:
    """The "fixed" policy (EVAL-1): the top-ranked eligible intervention for this error type
    from the static evidence table, or None if nothing is eligible. No randomness, and the
    learner's matrix is deliberately not an argument.

    "Top-ranked" is the evidence table's RANK, not the starting estimate derived from it. The
    two disagree for visual_reversal: letter_anchoring is rank 1 (estimate 0.50), spacing is
    rank 2 (0.55), so this returns letter_anchoring while a fresh adaptive matrix favours
    spacing. Pairs with no evidence row rank after ranked ones; remaining ties (all of
    omission) go to the order of the candidates, which is the eligibility list's order."""
    if candidates is None:
        candidates = generate_candidates(error_type)
    if not candidates:
        return None

    def rank(c):
        entry = EVIDENCE_PRIORS.get((error_type, c))
        return entry[1] if entry else float("inf")

    return min(candidates, key=rank)  # min() keeps the first of equal ranks
