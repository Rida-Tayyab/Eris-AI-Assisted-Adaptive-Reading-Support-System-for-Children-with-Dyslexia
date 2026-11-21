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

from .types import InterventionRecord


def binary_recovery_reward(error_recurred: bool) -> float:
    """error_recurred: True if the same error_type was observed again on the learner's
    next relevant attempt after the intervention; False if it was not."""
    return 0.0 if error_recurred else 1.0


def observe_recovery(
    intervention_history: List[InterventionRecord],
    error_type: str,
    recurred: bool,
) -> Optional[InterventionRecord]:
    """Finds the most recent un-rewarded InterventionRecord for this error_type and fills
    in its 'reward' field. Returns the updated record, or None if there was nothing pending
    for this error_type (e.g. on_error_detected was never called for it, or it was already
    resolved) - callers must treat None as 'nothing to learn from here', not as an error."""
    for record in reversed(intervention_history):
        if record["error_type"] == error_type and record["reward"] is None:
            record["reward"] = binary_recovery_reward(recurred)
            return record
    return None
