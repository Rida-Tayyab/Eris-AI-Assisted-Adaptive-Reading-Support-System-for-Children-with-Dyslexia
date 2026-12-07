"""EVAL-1: the "fixed" selection policy, the baseline the adaptive one is compared against."""
import copy
import json
import random

import pytest

from eris_intervention.eligibility import ELIGIBLE_INTERVENTIONS
from eris_intervention.engine import on_error_detected, on_recovery_observed
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.session_bridge import InterventionController
from eris_intervention.simulation import scenario_weak_responder
from eris_intervention.types import OUTCOME_RESOLVED, new_learner_state

# Written out, not computed, so a change to the ranking has to be made here on purpose.
TOP_RANKED = {
    "phonological_substitution": "syllable_highlight",
    "visual_reversal": "letter_anchoring",
    "whole_word_guessing": "morpheme_highlight",
    "hesitation": "pronunciation_playback",
    "repetition": "moving_word_highlight",
    "omission": "syllable_highlight",
}


def _picks(error_type, matrix, n=200, **kwargs):
    rng = random.Random(0)
    return [
        on_error_detected(new_learner_state(), matrix, error_type, "i", rng=rng, **kwargs)
        for _ in range(n)
    ]


@pytest.mark.parametrize("error_type", sorted(ELIGIBLE_INTERVENTIONS))
def test_fixed_always_picks_the_top_ranked_one(error_type):
    matrix = new_learner_matrix(build_shared_matrix())
    picks = _picks(error_type, matrix, epsilon=1.0, policy="fixed")
    assert set(picks) == {TOP_RANKED[error_type]}


@pytest.mark.parametrize("error_type", sorted(ELIGIBLE_INTERVENTIONS))
def test_fixed_ignores_what_the_learner_matrix_has_learned(error_type):
    matrix = new_learner_matrix(build_shared_matrix())
    matrix[error_type] = {c: 1.0 for c in matrix[error_type]}
    matrix[error_type][TOP_RANKED[error_type]] = 0.0
    assert set(_picks(error_type, matrix, policy="fixed")) == {TOP_RANKED[error_type]}


def test_fixed_picks_only_from_the_given_candidates():
    picks = _picks("hesitation", {}, policy="fixed",
                   candidates=["font_size_increase", "sentence_shortening"])
    assert set(picks) == {"sentence_shortening"}
    assert set(_picks("hesitation", {}, policy="fixed", candidates=[])) == {None}


def test_adaptive_is_the_default_and_still_explores():
    matrix = new_learner_matrix(build_shared_matrix())
    default = _picks("hesitation", matrix)
    assert default == _picks("hesitation", matrix, policy="adaptive")
    assert set(default) == set(ELIGIBLE_INTERVENTIONS["hesitation"])


def test_unknown_policy_is_refused_before_anything_changes():
    state, matrix = new_learner_state(), new_learner_matrix(build_shared_matrix())
    untouched = copy.deepcopy(state)
    with pytest.raises(ValueError):
        on_error_detected(state, matrix, "repetition", "i", policy="Fixed")
    assert state == untouched
    on_error_detected(state, matrix, "repetition", "i")
    pending = copy.deepcopy(state)
    with pytest.raises(ValueError):
        on_recovery_observed(state, matrix, "repetition", "i", recurred=False, policy="Fixed")
    assert state == pending
    with pytest.raises(ValueError):
        InterventionController(state, matrix, policy="Fixed")


def test_vertical_slice_fixed_never_updates_the_learner_matrix():
    """The test_vertical_slice.py loop under the fixed policy, with a learner for whom the
    top-ranked pick is the wrong one: rewards are still recorded, nothing is learned."""
    error_type = "phonological_substitution"
    learner = scenario_weak_responder(rng=random.Random(3))
    state = new_learner_state()
    matrix = new_learner_matrix(build_shared_matrix())
    before = copy.deepcopy(matrix)
    for i in range(400):
        chosen = on_error_detected(state, matrix, error_type, f"item_{i}", policy="fixed")
        recurred = learner.observe_recovery(error_type, chosen)
        on_recovery_observed(state, matrix, error_type, f"item_{i}", recurred, policy="fixed")
        assert matrix == before
    history = state["intervention_history"]
    assert {r["intervention_id"] for r in history} == {TOP_RANKED[error_type]}
    assert {r["outcome"] for r in history} == {OUTCOME_RESOLVED}
    assert {r["reward"] for r in history} == {0.0, 1.0}


def _segment(sid, *error_types):
    return {"segment_id": sid,
            "candidate_errors": [{"type": t, "reliability": "high"} for t in error_types]}


SEGMENTS = [
    _segment("s1", "repetition"), _segment("s2", "repetition"),  # recurred
    _segment("s3"),                                              # nothing: recovered
    _segment("s4", "omission"), _segment("s5"),                  # recovered
]


def _run_session(policy):
    state, matrix = new_learner_state(), new_learner_matrix(build_shared_matrix())
    controller = InterventionController(state, matrix, policy=policy, rng=random.Random(0))
    for segment in SEGMENTS:
        controller.on_segment_done(segment)
    return controller


def test_session_differs_between_policies_only_in_picks_and_learning():
    fixed, adaptive = _run_session("fixed"), _run_session("adaptive")

    def shared(c):
        return [(r["error_type"], r["reward"], r["outcome"])
                for r in c.learner_state["intervention_history"]]

    assert shared(fixed) == shared(adaptive)
    assert fixed.learner_state["error_profile"] == adaptive.learner_state["error_profile"]
    assert fixed.learner_matrix == build_shared_matrix()
    assert adaptive.learner_matrix != build_shared_matrix()


def test_policy_survives_snapshot_and_older_snapshots_are_adaptive():
    controller = _run_session("fixed")
    snapshot = json.loads(json.dumps(controller.snapshot()))
    state, matrix = controller.learner_state, controller.learner_matrix
    assert InterventionController.restore(snapshot, state, matrix).policy == "fixed"
    del snapshot["settings"]["policy"]  # stored before the setting existed
    assert InterventionController.restore(snapshot, state, matrix).policy == "adaptive"
