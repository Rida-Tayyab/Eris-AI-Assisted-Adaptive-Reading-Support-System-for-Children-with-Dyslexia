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
            {"type": "hesitation", "word": "pause", "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    # word_substitution should NOT trigger intervention
    assert len(controller.last_interventions) == 1, f"Expected 1, got {len(controller.last_interventions)}"
    assert controller.last_interventions[0]["error_type"] == "hesitation"
    
    # word_substitution should NOT be in error_profile
    assert "word_substitution" not in learner_state["error_profile"]
    assert learner_state["error_profile"].get("hesitation", 0) == 1
    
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


# === TESTS FOR DURATION-TIERED HESITATION (FIX 2) ===

def test_hesitation_mid_tier_3_to_6s():
    """3-6s gap: selects from restricted list (no pronunciation_playback), logged to history."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix, epsilon=0.0)
    
    result = {
        "segment_id": "seg_1",
        "asr": {
            "words": [
                {"word": "the", "start": 0.5, "end": 0.8},
                {"word": "cat", "start": 4.5, "end": 5.0},  # 3.7s gap
            ]
        },
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "word_index": 1, "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    assert len(controller.last_interventions) == 1
    intervention = controller.last_interventions[0]
    
    # Must NOT be pronunciation_playback (reserved for tier 2)
    assert intervention["intervention_id"] != "pronunciation_playback",         f"Mid-tier used pronunciation_playback: {intervention['intervention_id']}"
    
    # Should be from hesitation's eligible list
    from eris_intervention.eligibility import eligible_interventions_for
    eligible = eligible_interventions_for("hesitation")
    assert intervention["intervention_id"] in eligible
    
    # Should be logged to intervention_history (for Q-learning)
    assert len(learner_state["intervention_history"]) == 1,         f"Expected 1 history entry, got {len(learner_state['intervention_history'])}"
    
    # Should be in pending (tracked for recovery)
    assert len(controller._pending) == 1
    
    print("hesitation with no timestamps uses fallback: PASSED")

    print(f"hesitation mid-tier (3.7s gap) selected {intervention['intervention_id']}: PASSED")


def test_hesitation_severe_tier_6s_plus():
    """>=6s gap: forces pronunciation_playback, NOT logged to intervention_history."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "asr": {
            "words": [
                {"word": "the", "start": 0.5, "end": 0.8},
                {"word": "cat", "start": 7.0, "end": 7.5},  # 6.2s gap
            ]
        },
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "word_index": 1, "reliability": "medium"},
        ],
    }
    
    history_before = len(learner_state["intervention_history"])
    controller.on_segment_done(result)
    history_after = len(learner_state["intervention_history"])
    
    assert len(controller.last_interventions) == 1
    intervention = controller.last_interventions[0]
    
    # Must be pronunciation_playback (forced)
    assert intervention["intervention_id"] == "pronunciation_playback",         f"Severe tier did not force pronunciation_playback: {intervention['intervention_id']}"
    
    # Should have "note" indicating forced
    assert "note" in intervention
    assert "forced_safety_net" in intervention["note"]
    
    # Should NOT be logged to intervention_history (deterministic safety net)
    assert history_after == history_before,         f"Forced safety net was logged to history: {history_before} -> {history_after}"
    
    # Should NOT be in pending (not tracked for Q-learning)
    assert len(controller._pending) == 0
    
    print("hesitation severe tier (6.2s gap) forced pronunciation_playback, not logged: PASSED")


def test_hesitation_short_gap_normal_processing():
    """<3s gap: normal processing, logged to history."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "asr": {
            "words": [
                {"word": "the", "start": 0.5, "end": 0.8},
                {"word": "cat", "start": 2.0, "end": 2.5},  # 1.2s gap
            ]
        },
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "word_index": 1, "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result)
    
    # Should process normally
    assert len(controller.last_interventions) == 1
    assert len(controller._pending) == 1
    
    print("hesitation with no timestamps uses fallback: PASSED")

    print("hesitation short gap (1.2s) uses normal processing: PASSED")


def test_hesitation_no_timestamps_fallback():
    """No timestamps: fallback to normal processing, no crash."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "seg_1",
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "reliability": "medium"},  # No word_index
        ],
    }
    
    controller.on_segment_done(result)
    
    # Should process normally despite missing timestamps
    assert len(controller.last_interventions) == 1
    assert len(controller._pending) == 1
    
    print("hesitation with no timestamps uses fallback: PASSED")

    

def test_hesitation_mid_tier_learning_roundtrip():
    """Proves mid-tier interventions actually update the Q-matrix after recovery observation."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix, epsilon=0.0)
    
    # Segment 1: 3.7s hesitation triggers mid-tier intervention
    result1 = {
        "segment_id": "seg_1",
        "asr": {
            "words": [
                {"word": "the", "start": 0.5, "end": 0.8},
                {"word": "cat", "start": 4.5, "end": 5.0},  # 3.7s gap
            ]
        },
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "word_index": 1, "reliability": "medium"},
        ],
    }
    
    controller.on_segment_done(result1)
    
    # Capture which intervention was selected
    assert len(controller.last_interventions) == 1
    intervention_id = controller.last_interventions[0]["intervention_id"]
    assert intervention_id != "pronunciation_playback", "Mid-tier should not select pronunciation_playback"
    
    # Capture Q-value before recovery
    q_before = learner_matrix["hesitation"].get(intervention_id, 0.5)
    
    # Segment 2: No hesitation recurs (recovery observed)
    result2 = {
        "segment_id": "seg_2",
        "asr": {"words": [{"word": "sat", "start": 0.0, "end": 0.5}]},
        "candidate_errors": [],  # No errors - recovery!
    }
    
    controller.on_segment_done(result2)
    
    # Q-value should have increased (reward=1.0 for recovery)
    q_after = learner_matrix["hesitation"].get(intervention_id, 0.5)
    assert q_after > q_before,         f"Q-value did not increase after recovery: {q_before} -> {q_after}"
    
    # The intervention should have been resolved (reward filled in)
    history = learner_state["intervention_history"]
    assert len(history) == 1
    assert history[0]["reward"] is not None,         f"Reward was not filled in: {history[0]}"
    assert history[0]["reward"] == 1.0, "Expected reward=1.0 for recovery"
    
    print(f"hesitation mid-tier learning roundtrip: Q({intervention_id}) {q_before:.3f} -> {q_after:.3f}: PASSED")


if __name__ == "__main__":
    # Run all tests
    test_word_substitution_filtered()
    test_insertion_filtered()
    test_hesitation_mid_tier_3_to_6s()
    test_hesitation_severe_tier_6s_plus()
    test_hesitation_short_gap_normal_processing()
    test_hesitation_no_timestamps_fallback()
    test_hesitation_mid_tier_learning_roundtrip()
    print("ALL NEW TESTS PASSED")




