"""eris_intervention/engine.py - SCRUM-105: orchestration for the vertical slice.

Two entry points, matching the two halves of the detect -> intervene -> observe -> learn
loop:
    on_error_detected()    - called when the error-detection pipeline reports an error.
    on_recovery_observed()  - called once the recovery window has passed and we know
                              whether the same error_type recurred.

Everything heavier (contextual features beyond error_type, discounting/fading,
composite reward) is deliberately NOT here yet - this is the vertical slice: the crudest
version of the full loop that still actually closes end to end, so every later upgrade
(Thompson Sampling, personalization fading, composite reward) has a working baseline to
beat. See tests/test_vertical_slice.py for proof this loop actually learns, not just runs.
"""
import random
from typing import Any, Dict, List, Optional

from .evidence_priors import initial_estimate_for
from .reward import close_unresolved, observe_recovery
from .selector import MODE_FIXED, choose_intervention, select_fixed_intervention
from .types import OUTCOME_PENDING, POLICY_ADAPTIVE, POLICY_FIXED, validate_policy

LEARNING_RATE = 0.2  # eta in Q_new = Q_old + eta * (R - Q_old)


def on_error_detected(
    learner_state,
    learner_matrix,
    error_type: str,
    item_id: str,
    epsilon: float = 0.2,
    candidates: Optional[List[str]] = None,
    rng: Optional[random.Random] = None,
    policy: str = POLICY_ADAPTIVE,
    decision: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Picks an intervention for this error, logs it as pending (reward=None) in the
    learner's intervention_history, bumps the raw error_profile count, and returns the
    intervention_id to actually show - or None if nothing was eligible (caller must fall
    back to showing no intervention, not crash).
    
    Args:
        learner_state: State dict containing intervention_history and error_profile
        learner_matrix: Q-value matrix for this learner
        error_type: Type of error detected
        item_id: Identifier for the item/segment where error occurred
        epsilon: Exploration rate (default 0.2)
        candidates: Optional list of intervention ids to select from. When provided,
                   restricts selection to this list instead of all eligible interventions.
                   When None (the default), behaves exactly as before - all existing call
                   sites keep working unchanged.
        rng: Optional random.Random passed through to choose_intervention() so the
             epsilon-greedy draw can be seeded (tests, reproducible simulations). When
             None (the default), the global `random` module is used, exactly as before.
        policy: "adaptive" (default) or "fixed" (EVAL-1 baseline: see
                select_fixed_intervention(); learner_matrix, epsilon and rng are unused).
        decision: Optional dict the caller wants filled with why this one was picked:
             "mode" ("explore", "exploit" or "fixed"), "estimate" (the pick's estimate at that
             moment) and "estimates" (every eligible candidate's). The fixed policy looks at no
             estimate, so there they are None and empty. Left empty when nothing was eligible.
             The picks themselves do not depend on it.
    """
    if validate_policy(policy) == POLICY_FIXED:
        intervention_id = select_fixed_intervention(error_type, candidates=candidates)
        if intervention_id is not None and decision is not None:
            decision.update(mode=MODE_FIXED, estimate=None, estimates={})
    else:
        choice = choose_intervention(
            error_type, learner_matrix, epsilon=epsilon, rng=rng, candidates=candidates
        )
        intervention_id = choice.intervention_id if choice else None
        if choice is not None and decision is not None:
            decision.update(
                mode=choice.mode,
                estimate=choice.estimates[choice.intervention_id],
                estimates=dict(choice.estimates),
            )

    learner_state["error_profile"][error_type] = (
        learner_state["error_profile"].get(error_type, 0) + 1
    )

    if intervention_id is None:
        return None

    learner_state["intervention_history"].append({
        "error_type": error_type,
        "intervention_id": intervention_id,
        "reward": None,
        "outcome": OUTCOME_PENDING,
    })
    return intervention_id


def on_recovery_observed(
    learner_state,
    learner_matrix,
    error_type: str,
    item_id: str,
    recurred: bool,
    policy: str = POLICY_ADAPTIVE,
    outcome: Optional[Dict[str, Any]] = None,
) -> Optional[float]:
    """Fills in the reward for the most recent pending intervention of this error_type,
    then updates learner_matrix[error_type][intervention_id] with the incremental
    Q-update rule (Q_new = Q_old + eta * (R - Q_old)). Returns the new Q-value, or None
    if there was no pending intervention to resolve (e.g. on_error_detected returned None
    for this error last time - nothing was actually shown, so there's nothing to learn
    from). item_id is accepted for future use (matching interventions to the specific
    item they were triggered on, once multiple errors can be pending at once) - the MVP
    loop assumes at most one pending intervention per error_type at a time.

    With policy="fixed" the record is resolved and rewarded the same way, but learner_matrix
    is not touched, and the return value is None (no estimate was updated).

    outcome: optional dict the caller wants filled with what was scored: "reward", "q_before"
    and "q_after". Left empty when there was nothing pending.
    """
    validate_policy(policy)  # before the record is touched
    record = observe_recovery(learner_state["intervention_history"], error_type, recurred)
    if record is None:
        return None
    if policy == POLICY_FIXED:
        if outcome is not None:  # scored all the same; no estimate moved
            outcome.update(reward=record["reward"], q_before=None, q_after=None)
        return None

    intervention_id = record["intervention_id"]
    reward = record["reward"]
    # Missing cell (stale matrix): start from what a fresh learner's matrix would hold -
    # the same fallback select_intervention() ranks it at.
    old_q = learner_matrix[error_type].get(
        intervention_id, initial_estimate_for(error_type, intervention_id)
    )
    new_q = old_q + LEARNING_RATE * (reward - old_q)
    learner_matrix[error_type][intervention_id] = new_q
    if outcome is not None:
        outcome.update(reward=reward, q_before=old_q, q_after=new_q)
    return new_q


def on_recovery_unresolved(
    learner_state,
    error_type: str,
    item_id: str,
    outcome: str,
):
    """Closes the most recent pending intervention of this error_type WITHOUT scoring it:
    outcome is "inconclusive" (the error reappeared only below min_reliability) or
    "session_ended" (the session ended before the recovery window closed). No reward, no
    Q-value update - the record just says why it was never scored. Returns the record, or
    None if nothing was pending. item_id is accepted for symmetry with
    on_recovery_observed() and future per-item matching."""
    return close_unresolved(learner_state["intervention_history"], error_type, outcome)
