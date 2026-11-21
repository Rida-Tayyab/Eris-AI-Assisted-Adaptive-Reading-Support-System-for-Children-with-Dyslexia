"""Acceptance test for SCRUM-62, checked against the stated acceptance criteria:
  - Learner state can be initialized.
  - All three required fields exist.
  - Skill scores are represented as floats.
  - Error profiles contain raw counts.
  - Intervention history starts empty.
  - Temporary session observations are not stored inside persistent learner state.
"""
from eris_intervention.types import LearnerState, new_learner_state, DEFAULT_SKILLS, DEFAULT_ERROR_TYPES


def test_new_learner_state():
    state = new_learner_state()

    # All three required fields exist, nothing else snuck in (no session-observation fields).
    assert set(state.keys()) == {"skill_profile", "error_profile", "intervention_history"}, \
        f"unexpected top-level keys: {set(state.keys())}"

    # Skill scores are floats, covering exactly the expected skills.
    assert set(state["skill_profile"].keys()) == set(DEFAULT_SKILLS)
    assert all(isinstance(v, float) for v in state["skill_profile"].values())

    # Error profile holds raw int counts, starting at zero, covering all six error types.
    assert set(state["error_profile"].keys()) == set(DEFAULT_ERROR_TYPES)
    assert len(DEFAULT_ERROR_TYPES) == 6, "proposal defines six error categories"
    assert all(isinstance(v, int) for v in state["error_profile"].values())
    assert all(v == 0 for v in state["error_profile"].values())

    # Intervention history starts empty.
    assert state["intervention_history"] == []

    print("SCRUM-62 acceptance criteria: PASSED")
    print(state)


if __name__ == "__main__":
    test_new_learner_state()
