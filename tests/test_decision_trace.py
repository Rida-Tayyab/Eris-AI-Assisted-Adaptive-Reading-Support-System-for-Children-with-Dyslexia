"""tests/test_decision_trace.py - RS-4: the loop records why it picked what it picked and how
each pick ended, without changing a single decision.

No database: the controller keeps the trace in its own state, so it is saved with the
controller snapshot (SCRUM-129) and read back by the session inspector.
"""
import copy
import json
import random

import pytest

from eris_intervention.candidates import generate_candidates
from eris_intervention.engine import on_error_detected, on_recovery_observed
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.selector import (
    MODE_EXPLOIT,
    MODE_EXPLORE,
    choose_intervention,
    select_intervention,
)
from eris_intervention.session_bridge import InterventionController
from eris_intervention.types import OUTCOME_PENDING, new_learner_state

ERROR_TYPES = ["phonological_substitution", "repetition", "omission", "visual_reversal"]


def _err(error_type, word="cat", reliability="high"):
    return {"type": error_type, "word": word, "reliability": reliability}


def _seg(segment_id, *errors):
    return {"segment_id": segment_id, "candidate_errors": list(errors)}


def _controller(seed=0, **settings):
    state = new_learner_state()
    matrix = new_learner_matrix(build_shared_matrix())
    return InterventionController(state, matrix, rng=random.Random(seed), **settings)


def _old_select(error_type, matrix, epsilon, rng):
    """select_intervention() exactly as it was before the trace existed."""
    from eris_intervention.evidence_priors import initial_estimate_for

    candidates = generate_candidates(error_type)
    if rng.random() < epsilon:
        return rng.choice(candidates)
    estimates = matrix.get(error_type, {})
    best = max(estimates.get(c, initial_estimate_for(error_type, c)) for c in candidates)
    return rng.choice([
        c for c in candidates
        if estimates.get(c, initial_estimate_for(error_type, c)) == best
    ])


# --- the pick -------------------------------------------------------------------------------


def test_the_same_seed_gives_the_same_picks_as_before():
    """Reading the estimates first must not move the rng: every seed picks what it always did."""
    matrix = new_learner_matrix(build_shared_matrix())
    for error_type in ERROR_TYPES:
        for seed in range(200):
            expected = _old_select(error_type, matrix, 0.2, random.Random(seed))
            assert select_intervention(error_type, matrix, 0.2, random.Random(seed)) == expected
            choice = choose_intervention(error_type, matrix, 0.2, random.Random(seed))
            assert choice.intervention_id == expected


def test_exploit_picks_the_highest_estimate_and_says_so():
    matrix = new_learner_matrix(build_shared_matrix())
    candidates = generate_candidates("phonological_substitution")
    matrix["phonological_substitution"][candidates[-1]] = 0.99

    choice = choose_intervention("phonological_substitution", matrix, epsilon=0.0)

    assert (choice.intervention_id, choice.mode) == (candidates[-1], MODE_EXPLOIT)
    assert set(choice.estimates) == set(candidates)
    assert choice.estimates[candidates[-1]] == max(choice.estimates.values()) == 0.99


def test_explore_is_flagged_even_when_the_random_pick_is_the_best_one():
    matrix = new_learner_matrix(build_shared_matrix())
    for seed in range(20):
        choice = choose_intervention(
            "omission", matrix, epsilon=1.0, rng=random.Random(seed)
        )
        assert choice.mode == MODE_EXPLORE
        assert choice.intervention_id in choice.estimates


def test_nothing_eligible_is_no_choice():
    assert choose_intervention("not_an_error_type", {}, epsilon=0.0) is None


# --- the engine ------------------------------------------------------------------------------


def test_the_engine_fills_in_the_decision_only_when_asked():
    state = new_learner_state()
    matrix = new_learner_matrix(build_shared_matrix())
    decision = {}

    picked = on_error_detected(
        state, matrix, "repetition", "s1", epsilon=0.0, rng=random.Random(1), decision=decision
    )
    quiet = on_error_detected(
        new_learner_state(), new_learner_matrix(build_shared_matrix()),
        "repetition", "s1", epsilon=0.0, rng=random.Random(1),
    )

    assert picked == quiet
    assert decision["mode"] == MODE_EXPLOIT
    assert decision["estimate"] == decision["estimates"][picked]


def test_the_engine_reports_what_a_recovery_scored():
    state = new_learner_state()
    matrix = new_learner_matrix(build_shared_matrix())
    on_error_detected(state, matrix, "repetition", "s1", epsilon=0.0)
    scored = {}

    new_q = on_recovery_observed(state, matrix, "repetition", "s2", recurred=False, outcome=scored)

    assert scored["reward"] == 1.0
    assert scored["q_after"] == new_q
    assert scored["q_after"] == pytest.approx(scored["q_before"] + 0.2 * (1.0 - scored["q_before"]))


# --- the controller's trace ------------------------------------------------------------------


def test_a_pick_is_traced_with_its_reason_and_waits_for_its_outcome():
    controller = _controller(epsilon=0.0)

    controller.on_segment_done(_seg("s1", _err("repetition", word="the")))

    [entry] = controller.trace
    assert entry["segment_id"] == "s1" and entry["error_type"] == "repetition"
    assert entry["word"] == "the"
    assert entry["mode"] == MODE_EXPLOIT
    assert entry["estimate"] == entry["estimates"][entry["intervention_id"]]
    assert entry["outcome"] == OUTCOME_PENDING
    assert entry["reward"] is None and entry["resolved_in"] is None


def test_recovered_recurred_inconclusive_and_session_ended_are_each_traced():
    # Two types compete in one segment, so let two picks through (the config allows one).
    controller = _controller(
        epsilon=0.0, recovery_window_segments=1, max_interventions_per_segment=2
    )
    controller.on_segment_done(_seg("s1", _err("repetition"), _err("omission")))
    controller.on_segment_done(
        _seg("s2", _err("repetition"), _err("omission", reliability="low"))
    )  # repetition came back; omission only weakly, so that is unclear
    controller.on_segment_done(_seg("s3", _err("phonological_substitution")))
    controller.close()  # the s3 pick has had no segment after it

    by_segment = {(e["segment_id"], e["error_type"]): e for e in controller.trace}
    assert by_segment[("s1", "repetition")]["outcome"] == "recurred"
    assert by_segment[("s1", "repetition")]["reward"] == 0.0
    assert by_segment[("s1", "repetition")]["resolved_in"] == "s2"
    assert by_segment[("s1", "omission")]["outcome"] == "inconclusive"
    assert by_segment[("s1", "omission")]["reward"] is None
    assert by_segment[("s2", "repetition")]["outcome"] == "recovered"
    assert by_segment[("s2", "repetition")]["resolved_in"] == "s3"
    assert by_segment[("s3", "phonological_substitution")]["outcome"] == "session_ended"
    assert by_segment[("s3", "phonological_substitution")]["reward"] is None
    assert all(e["outcome"] != OUTCOME_PENDING for e in controller.trace)


def test_a_recovery_is_traced_with_the_estimate_before_and_after():
    controller = _controller(epsilon=0.0, recovery_window_segments=1)
    controller.on_segment_done(_seg("s1", _err("repetition")))
    controller.on_segment_done(_seg("s2"))                         # it did not come back

    [entry] = controller.trace
    assert entry["outcome"] == "recovered" and entry["reward"] == 1.0
    assert entry["resolved_in"] == "s2"
    assert entry["q_before"] == entry["estimate"]
    assert entry["q_after"] == pytest.approx(entry["q_before"] + 0.2 * (1.0 - entry["q_before"]))


def test_the_trace_agrees_with_the_intervention_history():
    controller = _controller(seed=3, epsilon=0.3)
    for number in range(12):
        errors = [_err(ERROR_TYPES[number % 3])] if number % 4 else []
        controller.on_segment_done(_seg(f"s{number}", *errors))
    controller.close()

    history = controller.learner_state["intervention_history"]
    assert [(e["error_type"], e["intervention_id"]) for e in controller.trace] == [
        (r["error_type"], r["intervention_id"]) for r in history
    ]
    for entry, record in zip(controller.trace, history):
        assert entry["reward"] == record["reward"]
        scored = record["outcome"] == "resolved"
        assert (entry["outcome"] in ("recovered", "recurred")) == scored
        if not scored:
            assert entry["outcome"] == record["outcome"]


def test_a_fixed_baseline_pick_is_traced_and_still_gets_its_outcome():
    """The fixed policy scores its picks but moves no estimate: they must not look like they
    are waiting for ever."""
    controller = _controller(policy="fixed", recovery_window_segments=1)
    before = copy.deepcopy(controller.learner_matrix)
    controller.on_segment_done(_seg("s1", _err("repetition")))
    controller.on_segment_done(_seg("s2"))                      # recovered
    controller.on_segment_done(_seg("s3", _err("repetition")))
    controller.on_segment_done(_seg("s4", _err("repetition")))  # recurred
    controller.close()

    first, second, third = controller.trace
    assert (first["mode"], first["estimate"], first["estimates"]) == ("fixed", None, {})
    assert (first["outcome"], first["reward"], first["resolved_in"]) == ("recovered", 1.0, "s2")
    assert (second["outcome"], second["reward"]) == ("recurred", 0.0)
    assert third["outcome"] == "session_ended"
    assert all(e["q_before"] is None and e["q_after"] is None for e in controller.trace)
    assert controller.learner_matrix == before
    history = controller.learner_state["intervention_history"]
    assert [e["reward"] for e in controller.trace] == [r["reward"] for r in history]


def test_the_trace_survives_saving_between_requests():
    controller = _controller(seed=5, epsilon=0.3, recovery_window_segments=2)
    for number in range(5):
        controller.on_segment_done(_seg(f"s{number}", _err(ERROR_TYPES[number % 3])))
    stored = json.loads(json.dumps(controller.snapshot()))

    # Own copies of the learner's state, as when they are loaded from the database.
    restored = InterventionController.restore(
        stored, copy.deepcopy(controller.learner_state),
        copy.deepcopy(controller.learner_matrix), rng=random.Random(5),
    )

    assert restored.trace == controller.trace and restored.trace
    restored.on_segment_done(_seg("s5"))
    controller.rng = random.Random(5)
    controller.on_segment_done(_seg("s5"))
    assert restored.trace == controller.trace


def test_a_snapshot_from_before_the_trace_still_restores():
    controller = _controller()
    controller.on_segment_done(_seg("s1", _err("repetition")))
    old = json.loads(json.dumps(controller.snapshot()))
    del old["state"]["trace"]

    restored = InterventionController.restore(
        old, controller.learner_state, controller.learner_matrix
    )

    assert restored.trace == []


@pytest.mark.parametrize("bad", ["x", [1], {"a": 1}])
def test_a_malformed_trace_is_refused(bad):
    controller = _controller()
    snapshot = json.loads(json.dumps(controller.snapshot()))
    snapshot["state"]["trace"] = bad

    with pytest.raises(ValueError):
        InterventionController.restore(
            snapshot, controller.learner_state, controller.learner_matrix
        )
