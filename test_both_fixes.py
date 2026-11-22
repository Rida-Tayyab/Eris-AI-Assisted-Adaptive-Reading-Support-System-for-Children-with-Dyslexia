"""Test both fixes: word_substitution filtering and tiered hesitation response."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from eris_intervention import (
    InterventionController,
    new_learner_state,
    new_learner_matrix,
    build_shared_matrix,
)

def test_word_substitution_filtered():
    """FIX 1: word_substitution should be filtered out, not trigger interventions."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "test_seg",
        "candidate_errors": [
            {"type": "word_substitution", "word": "test", "reliability": "medium"},
            {"type": "hesitation", "word": "pause", "reliability": "medium", "word_index": 1},
        ],
    }
    
    controller.on_segment_done(result)
    
    # word_substitution should NOT trigger intervention
    # hesitation SHOULD trigger (assuming timestamps unavailable, falls back to normal)
    assert len(controller.last_interventions) == 1, f"Expected 1 intervention, got {len(controller.last_interventions)}"
    assert controller.last_interventions[0]["error_type"] == "hesitation"
    
    # word_substitution should NOT be in error_profile
    assert "word_substitution" not in learner_state["error_profile"]
    assert learner_state["error_profile"].get("hesitation", 0) == 1
    
    print("✓ word_substitution correctly filtered")

def test_hesitation_mid_tier():
    """FIX 2: 3s-6s gap selects from restricted list (no pronunciation_playback)."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix, epsilon=0.0)  # No exploration
    
    result = {
        "segment_id": "test_seg",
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
    
    # Should NOT be pronunciation_playback (reserved for 6s+)
    assert intervention["intervention_id"] != "pronunciation_playback", \
        f"Mid-tier should not use pronunciation_playback, got {intervention['intervention_id']}"
    
    # Should be from hesitation's eligible list
    from eris_intervention.eligibility import eligible_interventions_for
    eligible = eligible_interventions_for("hesitation")
    assert intervention["intervention_id"] in eligible
    
    # Should be tracked in history (normal bandit decision)
    assert len(learner_state["intervention_history"]) == 1
    
    print(f"✓ Mid-tier (3.7s) selected: {intervention['intervention_id']} (not pronunciation_playback)")

def test_hesitation_severe_tier():
    """FIX 2: 6s+ gap forces pronunciation_playback, NOT tracked in history."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    result = {
        "segment_id": "test_seg",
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
    
    controller.on_segment_done(result)
    
    assert len(controller.last_interventions) == 1
    intervention = controller.last_interventions[0]
    
    # Must be pronunciation_playback (forced)
    assert intervention["intervention_id"] == "pronunciation_playback", \
        f"Severe tier should force pronunciation_playback, got {intervention['intervention_id']}"
    
    # Should have "note" indicating forced
    assert "note" in intervention
    assert "forced_safety_net" in intervention["note"]
    
    # Should NOT be in intervention_history (deterministic, not policy choice)
    assert len(learner_state["intervention_history"]) == 0, \
        "Forced safety net should not be logged to intervention_history"
    
    # Should NOT be in pending (not tracked for Q-learning)
    assert len(controller._pending) == 0
    
    print("✓ Severe tier (6.2s) forced pronunciation_playback, not tracked in history")

def test_hesitation_fallback():
    """FIX 2: Gap < 3s or no timestamps uses normal processing."""
    learner_state = new_learner_state()
    learner_matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(learner_state, learner_matrix)
    
    # Test 1: Short gap (< 3s)
    result = {
        "segment_id": "test_seg",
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
    
    # Should process normally - intervention selected, tracked in history
    assert len(controller.last_interventions) == 1
    assert len(learner_state["intervention_history"]) == 1
    
    print("✓ Short gap (1.2s) uses normal processing")
    
    # Test 2: No timestamps
    learner_state2 = new_learner_state()
    learner_matrix2 = new_learner_matrix(build_shared_matrix())
    controller2 = InterventionController(learner_state2, learner_matrix2)
    
    result2 = {
        "segment_id": "test_seg",
        "candidate_errors": [
            {"type": "hesitation", "word": "cat", "reliability": "medium"},  # No word_index
        ],
    }
    
    controller2.on_segment_done(result2)
    
    # Should process normally despite missing timestamps
    assert len(controller2.last_interventions) == 1
    assert len(learner_state2["intervention_history"]) == 1
    
    print("✓ No timestamps uses normal processing")

def test_phonological_omission_normalization():
    """Verify phonological_omission still normalizes correctly."""
    from eris_intervention.session_bridge import _normalize_error_type
    
    assert _normalize_error_type("phonological_omission") == "phonological_substitution"
    assert _normalize_error_type("phonological_substitution") == "phonological_substitution"
    print("✓ phonological_omission normalization preserved")

if __name__ == "__main__":
    test_word_substitution_filtered()
    test_hesitation_mid_tier()
    test_hesitation_severe_tier()
    test_hesitation_fallback()
    test_phonological_omission_normalization()
    print("\n✓✓✓ ALL TESTS PASSED ✓✓✓")
