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
        _segment("seg_1", [_error("repetition", "the")])
    )

    assert len(triggered) == 1
    assert triggered[0]["error_type"] == "repetition"
    assert triggered[0]["intervention_id"] in matrix["repetition"]
    assert len(controller._pending) == 1
    print("new error triggers an intervention: PASSED", triggered)


def test_recurrence_in_next_segment_counts_as_not_recovered():
    """Same error_type shows up again next segment -> recurred=True -> Q nudges DOWN
    (reward 0.0) toward the un-rewarded intervention that was pending."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["repetition"][intervention_id]

    # same error_type recurs on the very next segment
    controller.on_segment_done(_segment("seg_2", [_error("repetition", "cat")]))

    q_after = matrix["repetition"][intervention_id]
    assert q_after < q_before, f"expected Q to drop on recurrence, got {q_before} -> {q_after}"
    # the old record got resolved (recurred=True), but repetition is STILL present in
    # seg_2, so a brand new intervention gets triggered and re-queued in the same call -
    # _pending has exactly one entry again, just a fresh one, not the resolved one.
    assert len(controller._pending) == 1
    assert controller._pending[0]["error_type"] == "repetition"
    print("recurrence drops Q and re-triggers a fresh pending record: PASSED", q_before, "->", q_after)


def test_no_recurrence_after_window_counts_as_recovered():
    """Error_type does NOT show up again -> after the window closes -> recurred=False
    -> Q nudges UP (reward 1.0)."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["repetition"][intervention_id]

    # next segment has a DIFFERENT error type only - repetition didn't recur
    controller.on_segment_done(_segment("seg_2", [_error("omission", "dog")]))

    q_after = matrix["repetition"][intervention_id]
    assert q_after > q_before, f"expected Q to rise on recovery, got {q_before} -> {q_after}"
    # repetition's pending record is resolved and gone; omission's NEW error in seg_2
    # triggers its own fresh pending record, so _pending has one entry, just not
    # repetition's anymore.
    assert len(controller._pending) == 1
    assert controller._pending[0]["error_type"] == "omission"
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
        _segment("seg_1", [_error("repetition", "the", reliability="low")])
    )

    assert triggered == [], "a low-reliability detection must not trigger an intervention"
    assert controller._pending == []
    print("low-reliability error filtered out by default: PASSED")


def test_low_reliability_passes_when_threshold_lowered():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, min_reliability="low")

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("repetition", "the", reliability="low")])
    )

    assert len(triggered) == 1, "lowering min_reliability should let 'low' through"
    print("min_reliability is configurable: PASSED")


def test_at_most_one_intervention_per_error_type_per_segment():
    """Two words both flagged repetition in the SAME segment -> still only one
    intervention decision for repetition, not two."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)

    triggered = controller.on_segment_done(
        _segment("seg_1", [_error("repetition", "the"), _error("repetition", "cat")])
    )

    assert len(triggered) == 1
    assert len(controller._pending) == 1
    print("at most one intervention per error_type per segment: PASSED")


def test_recovery_window_of_two_waits_an_extra_segment():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=2)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = matrix["repetition"][intervention_id]

    # segment 2: no errors at all, but window=2 means repetition should still be pending
    controller.on_segment_done(_segment("seg_2", []))
    assert len(controller._pending) == 1, "window=2 should not resolve after only 1 segment"
    assert controller._pending[0]["segments_waited"] == 1
    assert matrix["repetition"][intervention_id] == q_before, "Q must not change yet"

    # segment 3: still no repetition - window closes now
    controller.on_segment_done(_segment("seg_3", []))
    assert controller._pending == []
    assert matrix["repetition"][intervention_id] > q_before
    print("recovery_window_segments=2 waits the extra segment: PASSED")


def test_returns_empty_list_when_no_candidate_errors():
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix)

    triggered = controller.on_segment_done(_segment("seg_1", []))
    assert triggered == []
    print("no candidate_errors -> empty triggered list, no crash: PASSED")


# === TESTS FOR word_substitution FILTERING (FIX 1) ===

def test_word_substitution_filtered():
    """word_substitution should be filtered out - no intervention, not in error_profile."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "candidate_errors": [
            {"type": "word_substitution", "word": "test", "reliability": "medium"},
            {"type": "repetition", "word": "pause", "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    # word_substitution should NOT trigger intervention
    assert len(controller.last_interventions) == 1, f"Expected 1, got {len(controller.last_interventions)}"
    assert controller.last_interventions[0]["error_type"] == "repetition"
    
    # word_substitution should NOT be in error_profile
    assert "word_substitution" not in learner_state["error_profile"]
    assert learner_state["error_profile"].get("repetition", 0) == 1
    
    print("word_substitution correctly filtered: PASSED")


def test_insertion_filtered():
    """insertion should also be filtered (it's in NON_ERROR_TYPES)."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "candidate_errors": [
            {"type": "insertion", "heard": "extra", "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    # insertion should NOT trigger intervention
    assert len(controller.last_interventions) == 0
    assert "insertion" not in learner_state["error_profile"]
    
    print("insertion correctly filtered: PASSED")


# === TEST FOR DISABLED HESITATION (SCRUM-108 PENDING) ===

def test_hesitation_disabled_but_counted():
    """Hesitation errors are detected and counted in error_profile, but produce NO intervention."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "reliability": "medium"},
            {"type": "repetition", "word": "dog", "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    # Hesitation should be counted in error_profile
    assert learner_state["error_profile"].get("hesitation", 0) == 1,         f"Hesitation not counted in error_profile: {learner_state['error_profile']}"
    
    # But NO intervention should be triggered for hesitation
    assert len(controller.last_interventions) == 1,         f"Expected 1 intervention (repetition), got {len(controller.last_interventions)}"
    assert controller.last_interventions[0]["error_type"] == "repetition",         "Only repetition should have triggered intervention"
    
    # Hesitation should NOT be in intervention_history
    assert len(learner_state["intervention_history"]) == 1,         f"Expected 1 history entry (repetition), got {len(learner_state['intervention_history'])}"
    assert learner_state["intervention_history"][0]["error_type"] == "repetition"
    
    # Hesitation should NOT be in pending
    assert len(controller._pending) == 1,         f"Expected 1 pending (repetition), got {len(controller._pending)}"
    assert controller._pending[0]["error_type"] == "repetition"
    
    print("hesitation disabled but counted: PASSED")


# === REVIEW-REQUIRED TYPES: COUNTED REGARDLESS OF RELIABILITY, NOT TRIGGERED ===

def test_candidate_reliability_types_counted_but_not_triggered_by_default():
    """The pipeline always emits visual_reversal / whole_word_guessing as reliability
    "candidate" (below the default "medium" threshold). They must still be counted in
    error_profile, but must NOT trigger an intervention, history entry, or pending entry."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix())

    triggered = controller.on_segment_done(_segment("seg_1", [
        _error("visual_reversal", "bed", reliability="candidate"),
        _error("whole_word_guessing", "house", reliability="candidate"),
    ]))

    assert triggered == []
    assert state["error_profile"]["visual_reversal"] == 1, state["error_profile"]
    assert state["error_profile"]["whole_word_guessing"] == 1, state["error_profile"]
    assert state["intervention_history"] == []
    assert controller._pending == []
    print("candidate-reliability types counted but not triggered: PASSED")


def test_candidate_reliability_types_counted_once_per_segment():
    """Two visual_reversal detections in one segment count once - the same
    one-decision-per-error-type-per-segment rule every other type follows."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix())

    controller.on_segment_done(_segment("seg_1", [
        _error("visual_reversal", "bed", reliability="candidate"),
        _error("visual_reversal", "dog", reliability="candidate"),
    ]))

    assert state["error_profile"]["visual_reversal"] == 1, state["error_profile"]
    print("candidate-reliability types counted once per segment: PASSED")


def test_candidate_reliability_types_trigger_without_double_count_when_threshold_lowered():
    """If the team later lowers min_reliability to "candidate", these types go through the
    normal trigger path - and must be counted exactly once, not once by the count-only
    path and again by on_error_detected()."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix(), min_reliability="candidate")

    triggered = controller.on_segment_done(_segment("seg_1", [
        _error("visual_reversal", "bed", reliability="candidate"),
    ]))

    assert len(triggered) == 1
    assert triggered[0]["error_type"] == "visual_reversal"
    assert state["error_profile"]["visual_reversal"] == 1, state["error_profile"]
    assert len(state["intervention_history"]) == 1
    print("lowered threshold triggers without double count: PASSED")


def test_other_types_below_threshold_still_not_counted():
    """Only the review-required types bypass the reliability gate for counting. A
    low-reliability repetition is still neither triggered nor counted (unchanged)."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix())

    controller.on_segment_done(_segment("seg_1", [
        _error("repetition", "the", reliability="low"),
    ]))

    assert state["error_profile"]["repetition"] == 0, state["error_profile"]
    print("other below-threshold types still not counted: PASSED")


# === RECURRENCE USES THE SAME RELIABILITY THRESHOLD AS TRIGGERING ===

def test_low_reliability_repeat_is_inconclusive():
    """A repeat that is below min_reliability is INCONCLUSIVE: it must be scored neither
    as recurred (Q down) nor as recovered (Q up). The pending record is cleared and no
    recovery event is recorded - on_recovery_observed() is never called for it."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    triggered = controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    intervention_id = triggered[0]["intervention_id"]
    q_before = dict(matrix["repetition"])

    controller.on_segment_done(_segment("seg_2", [
        _error("repetition", "the", reliability="low"),
    ]))

    assert matrix["repetition"] == q_before, (
        f"Q-values changed on an inconclusive repeat: {q_before} -> {matrix['repetition']}"
    )
    assert controller._pending == [], f"pending record not cleared: {controller._pending}"
    assert state["intervention_history"] == [
        {"error_type": "repetition", "intervention_id": intervention_id, "reward": None,
         "outcome": "inconclusive"},
    ], f"a recovery event was recorded: {state['intervention_history']}"
    assert controller.unresolved_counts == {"inconclusive": 1, "session_ended": 0}

    # And it stays unscored: a later quiet segment must not resolve it via the window.
    controller.on_segment_done(_segment("seg_3", []))
    assert matrix["repetition"] == q_before
    assert state["intervention_history"][0]["reward"] is None
    assert state["intervention_history"][0]["outcome"] == "inconclusive"
    print("low-reliability repeat is inconclusive: PASSED")


def test_reliable_repeat_still_counts_as_recurrence():
    """Regression guard: a repeat that DOES meet min_reliability is still a recurrence."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    controller = InterventionController(state, matrix, recovery_window_segments=1)

    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    controller.on_segment_done(_segment("seg_2", [_error("repetition", "the", reliability="high")]))

    assert state["intervention_history"][0]["reward"] == 0.0, state["intervention_history"]
    print("reliable repeat still counts as recurrence: PASSED")


def test_low_reliability_repeat_counts_when_threshold_lowered():
    """The recurrence filter follows min_reliability, not a hard-coded level."""
    state = new_learner_state()
    controller = InterventionController(
        state, _fresh_matrix(), recovery_window_segments=1, min_reliability="low",
    )

    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    controller.on_segment_done(_segment("seg_2", [_error("repetition", "the", reliability="low")]))

    assert state["intervention_history"][0]["reward"] == 0.0, state["intervention_history"]
    print("low-reliability repeat counts when threshold lowered: PASSED")


# === SESSION END: close() ===

def test_close_marks_open_interventions_session_ended_without_scoring():
    """Interventions still in their recovery window at session end are closed with
    outcome "session_ended": not scored either way, Q-values untouched, and counted."""
    state = new_learner_state()
    matrix = _fresh_matrix()
    # Two interventions open at once needs a cap of 2 (default is 1, SCRUM-69).
    controller = InterventionController(
        state, matrix, recovery_window_segments=3, max_interventions_per_segment=2,
    )

    controller.on_segment_done(_segment("seg_1", [
        _error("repetition", "the"), _error("omission", "a"),
    ]))
    q_before = {et: dict(matrix[et]) for et in ("repetition", "omission")}

    counts = controller.close()

    assert counts == {"inconclusive": 0, "session_ended": 2}
    assert controller.unresolved_counts == counts
    assert controller._pending == []
    assert [r["outcome"] for r in state["intervention_history"]] == ["session_ended"] * 2
    assert [r["reward"] for r in state["intervention_history"]] == [None, None]
    assert {et: matrix[et] for et in q_before} == q_before
    print("close() marks open interventions session_ended without scoring: PASSED")


def test_close_logs_how_many_were_left_open(caplog):
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix(), recovery_window_segments=3)
    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))

    with caplog.at_level("INFO", logger="eris_intervention.session_bridge"):
        controller.close()

    assert "1 intervention(s)" in caplog.text and "session_ended" in caplog.text, caplog.text


def test_close_leaves_already_resolved_records_alone():
    """Only still-pending interventions are closed; a resolved one keeps its score."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix(), recovery_window_segments=1)
    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    controller.on_segment_done(_segment("seg_2", []))  # window closes -> recovered

    counts = controller.close()

    assert counts == {"inconclusive": 0, "session_ended": 0}
    assert state["intervention_history"][0]["outcome"] == "resolved"
    assert state["intervention_history"][0]["reward"] == 1.0


def test_close_is_idempotent():
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix(), recovery_window_segments=3)
    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))

    first = controller.close()
    second = controller.close()

    assert first == second == {"inconclusive": 0, "session_ended": 1}
    assert len(state["intervention_history"]) == 1


def test_on_segment_done_after_close_raises():
    """A closed controller must not silently accept more segments."""
    controller = InterventionController(new_learner_state(), _fresh_matrix())
    controller.close()
    try:
        controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    except RuntimeError:
        pass
    else:
        raise AssertionError("on_segment_done() after close() should raise RuntimeError")


def test_scored_interventions_are_marked_resolved():
    """Both scored paths (recurred, recovered) set outcome "resolved"."""
    state = new_learner_state()
    controller = InterventionController(state, _fresh_matrix(), recovery_window_segments=1)

    controller.on_segment_done(_segment("seg_1", [_error("repetition", "the")]))
    controller.on_segment_done(_segment("seg_2", [_error("repetition", "the")]))  # recurred
    controller.on_segment_done(_segment("seg_3", []))  # second one recovers

    history = state["intervention_history"]
    assert [(r["outcome"], r["reward"]) for r in history] == [
        ("resolved", 0.0), ("resolved", 1.0),
    ], history


if __name__ == "__main__":
    # Original 9 tests
    test_new_error_triggers_an_intervention()
    test_recurrence_in_next_segment_counts_as_not_recovered()
    test_no_recurrence_after_window_counts_as_recovered()
    test_phonological_omission_normalizes_to_substitution()
    test_low_reliability_error_is_filtered_out_by_default()
    test_low_reliability_passes_when_threshold_lowered()
    test_at_most_one_intervention_per_error_type_per_segment()
    test_recovery_window_of_two_waits_an_extra_segment()
    test_returns_empty_list_when_no_candidate_errors()
    print("\nALL session_bridge TESTS PASSED\n")
    
    # SCRUM-107 fixes
    test_word_substitution_filtered()
    test_insertion_filtered()
    test_hesitation_disabled_but_counted()
    test_candidate_reliability_types_counted_but_not_triggered_by_default()
    test_candidate_reliability_types_counted_once_per_segment()
    test_candidate_reliability_types_trigger_without_double_count_when_threshold_lowered()
    test_other_types_below_threshold_still_not_counted()
    test_low_reliability_repeat_is_inconclusive()
    test_reliable_repeat_still_counts_as_recurrence()
    test_low_reliability_repeat_counts_when_threshold_lowered()
    test_close_marks_open_interventions_session_ended_without_scoring()
    test_close_leaves_already_resolved_records_alone()
    test_close_is_idempotent()
    test_on_segment_done_after_close_raises()
    test_scored_interventions_are_marked_resolved()
    # test_close_logs_how_many_were_left_open needs pytest's caplog fixture - run via pytest.
    print("ALL NEW TESTS PASSED")
