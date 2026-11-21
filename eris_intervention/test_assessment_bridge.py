"""Test for SCRUM-107's assessment -> LearnerState bridge, using the EXACT worked
example from the blueprint's section 8 (the grade-2 child who fails the Stage 4
fluency gate) - not a made-up fixture, so this test fails loudly if the bridge ever
drifts from the real contract shape."""
from eris_intervention.assessment_bridge import (
    extract_top_error_hint,
    seed_learner_state_from_assessment,
)
from eris_intervention.types import DEFAULT_ERROR_TYPES, DEFAULT_SKILLS

# Trimmed to the fields the bridge actually reads, straight from blueprint section 8.2.
SKILL_PROFILE_SNAPSHOT_EXAMPLE = {
    "id": "5f1c0a3e-...",
    "skills": {
        "blending": {"score": 1.0, "n_scorable": 2, "confidence": "low"},
        "segmenting": {"score": 1.0, "n_scorable": 2, "confidence": "low"},
        "letter_sound": {"score": 0.667, "n_scorable": 3, "confidence": "medium"},
        "simple_decoding": {"score": 1.0, "n_scorable": 3, "confidence": "medium"},
        "letter_id": {"score": 1.0, "n_scorable": 2, "confidence": "low"},
        "sight_word": {"score": 0.75, "n_scorable": 12, "confidence": "high"},
        "nonword": {"score": 0.667, "n_scorable": 3, "confidence": "medium"},
        "connected_text": {"score": 0.935, "n_scorable": 62, "confidence": "high"},
        "fluency": {"score": 0.569, "n_scorable": 62, "confidence": "high"},
        "comprehension": None,  # Stage 5 not reached
    },
}

# Trimmed from blueprint section 8.1.
LEARNER_PROFILE_EXAMPLE = {
    "child_id": "c3a8e7b2-...",
    "reading_profile": "growing_fluency",
    "top_error_types": ["hesitation", "repetition"],
}


def test_seed_maps_only_the_four_tracked_skills():
    state = seed_learner_state_from_assessment(SKILL_PROFILE_SNAPSHOT_EXAMPLE)

    assert set(state["skill_profile"].keys()) == set(DEFAULT_SKILLS)
    assert state["skill_profile"]["blending"] == 1.0
    assert state["skill_profile"]["letter_sound"] == 0.667
    assert state["skill_profile"]["sight_word"] == 0.75
    assert state["skill_profile"]["nonword_decoding"] == 0.667  # name translated
    print("skill mapping from real worked example: PASSED", state["skill_profile"])


def test_seed_leaves_error_profile_at_neutral_zero():
    """The blueprint has no error_profile_snapshots contract yet - this must NOT
    fabricate counts from top_error_types or anything else."""
    state = seed_learner_state_from_assessment(SKILL_PROFILE_SNAPSHOT_EXAMPLE)
    assert set(state["error_profile"].keys()) == set(DEFAULT_ERROR_TYPES)
    assert all(count == 0 for count in state["error_profile"].values())
    assert state["intervention_history"] == []
    print("error_profile correctly left unseeded (no fabricated counts): PASSED")


def test_null_score_keeps_neutral_default_not_zero():
    """A skill the child never reached (score=null) must NOT be read as score=0 -
    those mean different things per the blueprint's own section 1 convention."""
    snapshot_with_unreached_skill = {
        "skills": {**SKILL_PROFILE_SNAPSHOT_EXAMPLE["skills"], "blending": None},
    }
    state = seed_learner_state_from_assessment(snapshot_with_unreached_skill)
    assert state["skill_profile"]["blending"] == 0.5, (
        "a null/unreached skill must keep the neutral 0.5 default, not become 0.0"
    )
    print("null-score vs zero-score distinction respected: PASSED")


def test_top_error_hint_extraction_is_separate_from_state():
    hint = extract_top_error_hint(LEARNER_PROFILE_EXAMPLE)
    assert hint == ["hesitation", "repetition"]

    state = seed_learner_state_from_assessment(SKILL_PROFILE_SNAPSHOT_EXAMPLE)
    assert set(state.keys()) == {"skill_profile", "error_profile", "intervention_history"}, (
        "the hint must never get merged into LearnerState's fixed 3-key schema"
    )
    print("top_error_types hint kept separate from LearnerState: PASSED")


def test_missing_top_error_types_returns_empty_not_error():
    assert extract_top_error_hint({}) == []
    print("missing top_error_types handled gracefully: PASSED")


if __name__ == "__main__":
    test_seed_maps_only_the_four_tracked_skills()
    test_seed_leaves_error_profile_at_neutral_zero()
    test_null_score_keeps_neutral_default_not_zero()
    test_top_error_hint_extraction_is_separate_from_state()
    test_missing_top_error_types_returns_empty_not_error()
