"""tests/test_reward.py - InterventionRecord outcome life cycle.

pending -> resolved (scored), or pending -> inconclusive / session_ended (never scored).
Once a record leaves "pending" it must never be picked up and scored later.
"""
import pytest

from eris_intervention.engine import (
    on_error_detected,
    on_recovery_observed,
    on_recovery_unresolved,
)
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.reward import close_unresolved, observe_recovery
from eris_intervention.types import new_learner_state


def _record(error_type="repetition", intervention_id="sentence_shortening", **extra):
    return {"error_type": error_type, "intervention_id": intervention_id, "reward": None,
            **extra}


def test_new_records_start_pending():
    state = new_learner_state()
    on_error_detected(state, new_learner_matrix(build_shared_matrix()), "repetition", "i1")
    assert state["intervention_history"][0]["outcome"] == "pending"
    assert state["intervention_history"][0]["reward"] is None


def test_observe_recovery_marks_record_resolved():
    history = [_record(outcome="pending")]
    observe_recovery(history, "repetition", recurred=False)
    assert history[0] == _record(outcome="resolved", reward=1.0)


@pytest.mark.parametrize("outcome", ["inconclusive", "session_ended"])
def test_unresolved_record_is_never_scored_later(outcome):
    """After a record is closed as unresolved, a later recovery observation for the same
    error type finds nothing pending - it must not score the closed record."""
    state = new_learner_state()
    matrix = new_learner_matrix(build_shared_matrix())
    on_error_detected(state, matrix, "repetition", "i1")
    q_before = dict(matrix["repetition"])

    closed = on_recovery_unresolved(state, "repetition", "i1", outcome)
    assert closed is not None and closed["outcome"] == outcome

    assert on_recovery_observed(state, matrix, "repetition", "i2", recurred=True) is None
    assert state["intervention_history"][0]["reward"] is None
    assert state["intervention_history"][0]["outcome"] == outcome
    assert matrix["repetition"] == q_before


def test_unresolved_closes_only_the_latest_pending_of_that_type():
    history = [
        _record(outcome="resolved", reward=0.0),
        _record(outcome="pending"),
        _record(error_type="omission", intervention_id="spacing", outcome="pending"),
    ]
    close_unresolved(history, "repetition", "session_ended")
    assert [r["outcome"] for r in history] == ["resolved", "session_ended", "pending"]


def test_close_unresolved_returns_none_when_nothing_pending():
    assert close_unresolved([_record(outcome="resolved", reward=1.0)], "repetition",
                            "inconclusive") is None


def test_close_unresolved_rejects_unknown_outcome():
    """A typo'd outcome must fail loudly, not silently create a new category."""
    with pytest.raises(ValueError):
        close_unresolved([_record(outcome="pending")], "repetition", "session_end")


def test_legacy_record_without_outcome_is_treated_as_pending():
    """Histories saved before the outcome field existed (e.g. live_mic_test.py's JSON
    state) have unscored records with no 'outcome' key - they still resolve normally."""
    history = [_record()]  # no "outcome" key
    observe_recovery(history, "repetition", recurred=True)
    assert history[0] == _record(outcome="resolved", reward=0.0)
