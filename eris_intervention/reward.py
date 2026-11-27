"""eris_intervention/reward.py - SCRUM-104: binary MVP reward signal.

MVP reward is deliberately the simplest possible signal: did the SAME error_type recur on
this learner's next relevant attempt, within the recovery window, after the intervention
was shown? 1.0 = did not recur (recovered). 0.0 = recurred.

Composite reward (weighting in a "disruption" cost - how much the intervention slowed the
child down or broke reading flow) is explicitly deferred past the vertical slice (post-MVP,
Sprint 5+ per the roadmap) - do not add it here without also updating InterventionRecord
and every call site that currently assumes a single scalar reward.
"""
from typing import List, Optional

from .types import (
    OUTCOME_PENDING,
    OUTCOME_RESOLVED,
    UNRESOLVED_OUTCOMES,
    InterventionRecord,
)


def binary_recovery_reward(error_recurred: bool) -> float:
    """error_recurred: True if the same error_type was observed again on the learner's
    next relevant attempt after the intervention; False if it was not."""
    return 0.0 if error_recurred else 1.0


def _is_pending(record: InterventionRecord) -> bool:
    # Records saved before the "outcome" field existed have no such key; an unscored one
    # of those is treated as pending, which is what it meant at the time.
    return record.get("outcome", OUTCOME_PENDING) == OUTCOME_PENDING and record["reward"] is None


def _latest_pending(
    intervention_history: List[InterventionRecord], error_type: str,
) -> Optional[InterventionRecord]:
    for record in reversed(intervention_history):
        if record["error_type"] == error_type and _is_pending(record):
            return record
    return None


def observe_recovery(
    intervention_history: List[InterventionRecord],
    error_type: str,
    recurred: bool,
) -> Optional[InterventionRecord]:
    """Finds the most recent PENDING InterventionRecord for this error_type, fills in its
    'reward' and marks it resolved. Returns the updated record, or None if there was
    nothing pending for this error_type (e.g. on_error_detected was never called for it,
    or it was already resolved or closed as unresolved) - callers must treat None as
    'nothing to learn from here', not as an error."""
    record = _latest_pending(intervention_history, error_type)
    if record is None:
        return None
    record["reward"] = binary_recovery_reward(recurred)
    record["outcome"] = OUTCOME_RESOLVED
    return record


def close_unresolved(
    intervention_history: List[InterventionRecord],
    error_type: str,
    outcome: str,
) -> Optional[InterventionRecord]:
    """Marks the most recent PENDING InterventionRecord for this error_type as unresolved
    (outcome = "inconclusive" or "session_ended"). reward stays None and nothing is
    scored - but the record now says WHY it was never scored, instead of looking like it
    is still waiting. Returns the record, or None if nothing was pending."""
    if outcome not in UNRESOLVED_OUTCOMES:
        raise ValueError(f"outcome must be one of {UNRESOLVED_OUTCOMES}, got {outcome!r}")
    record = _latest_pending(intervention_history, error_type)
    if record is None:
        return None
    record["outcome"] = outcome
    return record
