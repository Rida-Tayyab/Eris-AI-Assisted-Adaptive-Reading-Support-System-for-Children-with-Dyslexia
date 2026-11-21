"""Test for SCRUM-107's live-session recovery tracker (session_bridge.py).

Uses fabricated `result` dicts shaped like eris/pipeline.py's fuse() output (per Kiro's
investigation report), NOT invented from scratch - each candidate_errors entry has
type/word/reliability like the real schema, just trimmed to what this module reads.
"""
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.session_bridge import InterventionController
from eris_intervention.types import new_learner_state


def _segment(segment_id, errors):
    return {"segment_id": segment_id, "candidate_errors": errors}


def _error(error_type, word, reliability="medium"):
    return {"type": error_type, "word": word, "reliability": reliability}


def _fresh_matrix():
    return new_learner_matrix(build_shared_matrix())


def test_new_error_triggers_an_intervention():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("hesitation", "the")])
    )

    assert len(triggered) == 1
    assert triggered[0]["error_type"] == "hesitation"
    assert triggered[0]["intervention_id"] in matrix["hesitation"]
    assert len(controller._pending) == 1
    print("new error triggers an intervention: PASSED", triggered)


def test_recurrence_in_next_segment_counts_as_not_recovered():
    """Same error_type shows up again next segment -> recurred=True -> Q nudges DOWN
    (reward 0.0) toward the un-rewarded intervention that was pending."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("hesitation", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["hesitation"][intervention_id]

    # same error_type recurs on the very next segment
    controller.on_segment_done(_segment("seg_2", [_error("hesitation", "cat")]))

    q_after = matrix["hesitation"][intervention_id]
    assert q_after < q_before, f"expected Q to drop on recurrence, got {q_before} -> {q_after}"
    # the old record got resolved (recurred=True), but hesitation is STILL present in
    # seg_2, so a brand new intervention gets triggered and re-queued in the same call -
    # _pending has exactly one entry again, just a fresh one, not the resolved one.
    assert len(controller._pending) == 1
    assert controller._pending[0]["error_type"] == "hesitation"
    print("recurrence drops Q and re-triggers a fresh pending record: PASSED", q_before, "->", q_after)


def test_no_recurrence_after_window_counts_as_recovered():
    """Error_type does NOT show up again -> after the window closes -> recurred=False
    -> Q nudges UP (reward 1.0)."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("hesitation", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["hesitation"][intervention_id]

    # next segment has a DIFFERENT error type only - hesitation didn't recur
    controller.on_segment_done(_segment("seg_2", [_error("repetition", "dog")]))

    q_after = matrix["hesitation"][intervention_id]
    assert q_after > q_before, f"expected Q to rise on recovery, got {q_before} -> {q_after}"
    # hesitation's pending record is resolved and gone; repetition's NEW error in seg_2
    # triggers its own fresh pending record, so _pending has one entry, just not
    # hesitation's anymore.
    assert len(controller._pending) == 1
    assert controller._pending[0]["error_type"] == "repetition"
    print("recovery raises Q and clears the resolved pending record: PASSED", q_before, "->", q_after)


def test_phonological_omission_normalizes_to_substitution():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("phonological_omission", "ship")])
    )

    assert len(triggered) == 1
    assert triggered[0]["error_type"] == "phonological_substitution", (
        "phonological_omission must be folded into phonological_substitution "
        "(see DECISION 1 in session_bridge.py docstring)"
    )
    print("phonological_omission normalization: PASSED", triggered)


def test_low_reliability_error_is_filtered_out_by_default():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)  # default min_reliability="medium"

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("hesitation", "the", reliability="low")])
    )

    assert triggered == [], "a low-reliability detection must not trigger an intervention"
    assert controller._pending == []
    print("low-reliability error filtered out by default: PASSED")


def test_low_reliability_passes_when_threshold_lowered():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, min_reliability="low")

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("hesitation", "the", reliability="low")])
    )

    assert len(triggered) == 1, "lowering min_reliability should let 'low' through"
    print("min_reliability is configurable: PASSED")


def test_at_most_one_intervention_per_error_type_per_segment():
    """Two words both flagged hesitation in the SAME segment -> still only one
    intervention decision for hesitation, not two."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("hesitation", "the"), _error("hesitation", "cat")])
    )

    assert len(triggered) == 1
    assert len(controller._pending) == 1
    print("at most one intervention per error_type per segment: PASSED")


def test_recovery_window_of_two_waits_an_extra_segment():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=2)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("hesitation", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["hesitation"][intervention_id]

    # segment 2: no errors at all, but window=2 means hesitation should still be pending
    controller.on_segment_done(_segment("seg_2", []))
    assert len(controller._pending) == 1, "window=2 should not resolve after only 1 segment"
    assert controller._pending[0]["segments_waited"] == 1
    assert matrix["hesitation"][intervention_id] == q_before, "Q must not change yet"

    # segment 3: still no hesitation - window closes now
    controller.on_segment_done(_segment("seg_3", []))
    assert controller._pending == []
    assert matrix["hesitation"][intervention_id] > q_before
    print("recovery_window_segments=2 waits the extra segment: PASSED")


def test_returns_empty_list_when_no_candidate_errors():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)

    triggered = controller.on_segment_done(_segment("seg_1", []))
    assert triggered == []
    print("no candidate_errors -> empty triggered list, no crash: PASSED")


if __name__ == "__main__":
    test_new_error_triggers_an_intervention()
    test_recurrence_in_next_segment_counts_as_not_recovered()
    test_no_recurrence_after_window_counts_as_recovered()
    test_phonological_omission_normalizes_to_substitution()
    test_low_reliability_error_is_filtered_out_by_default()
    test_low_reliability_passes_when_threshold_lowered()
    test_at_most_one_intervention_per_error_type_per_segment()
    test_recovery_window_of_two_waits_an_extra_segment()
    test_returns_empty_list_when_no_candidate_errors()
    print("\nALL session_bridge TESTS PASSED")
