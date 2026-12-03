"""Acceptance test for SCRUM-66/67. The critical check is independence: updating Learner A's
matrix must never affect Learner B's matrix or the shared matrix. Also covers the
evidence-informed priors added on top of SCRUM-66 (see evidence_priors.py)."""
from eris_intervention.eligibility import ELIGIBLE_INTERVENTIONS
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix


def test_shared_matrix_covers_all_eligible_pairs():
    shared = build_shared_matrix()
    assert set(shared.keys()) == set(ELIGIBLE_INTERVENTIONS.keys())
    for error_type, interventions in ELIGIBLE_INTERVENTIONS.items():
        assert set(shared[error_type].keys()) == set(interventions)
    print("SCRUM-66 acceptance criteria (coverage): PASSED")


def test_shared_matrix_flat_mode_still_available():
    """use_evidence_priors=False must still give the old flat behavior, for ablations."""
    shared = build_shared_matrix(use_evidence_priors=False)
    for error_type, interventions in ELIGIBLE_INTERVENTIONS.items():
        assert all(v == 0.5 for v in shared[error_type].values())
    print("flat-mode fallback: PASSED")


def test_shared_matrix_uses_evidence_priors_by_default():
    shared = build_shared_matrix()
    # The cited evidence table itself ranks phoneme_audio_cue above syllable_highlight,
    # but the team overrode that starting rank on 2026-12-02 (see evidence_priors.py) -
    # syllable_highlight now starts above phoneme_audio_cue. The assertion here checks
    # the two stay distinguishable (not that they match the literature's own rank),
    # since that's what SCRUM-66 actually requires.
    assert shared["phonological_substitution"]["syllable_highlight"] > \
        shared["phonological_substitution"]["phoneme_audio_cue"]
    # omission has no evidence-table row - every cell there should fall back to neutral 0.5.
    assert all(v == 0.5 for v in shared["omission"].values())
    print("SCRUM-66 evidence-informed priors: PASSED")


def test_learner_matrices_are_independent():
    shared = build_shared_matrix()
    learner_a = new_learner_matrix(shared)
    learner_b = new_learner_matrix(shared)
    original = shared["phonological_substitution"]["syllable_highlight"]

    # Mutate learner A only.
    learner_a["phonological_substitution"]["syllable_highlight"] = 0.9

    # Learner B and the shared matrix must be untouched.
    assert learner_b["phonological_substitution"]["syllable_highlight"] == original
    assert shared["phonological_substitution"]["syllable_highlight"] == original
    print("SCRUM-67 acceptance criteria: PASSED (learner matrices are independent)")


if __name__ == "__main__":
    test_shared_matrix_covers_all_eligible_pairs()
    test_shared_matrix_flat_mode_still_available()
    test_shared_matrix_uses_evidence_priors_by_default()
    test_learner_matrices_are_independent()
