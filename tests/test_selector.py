"""tests/test_selector.py - missing matrix cells fall back to the evidence prior everywhere.

A learner matrix can lack a cell for an eligible intervention (e.g. a matrix saved to disk
before that intervention was added to eligibility.py). The selector and the engine must
both treat that cell as initial_estimate_for(error_type, intervention_id) - the value a
brand-new learner's matrix would have started it at - so a stale matrix behaves exactly
like a fresh one, and the selector never ranks a cell at one value while the engine
updates it from another.
"""
import random
from copy import deepcopy

from eris_intervention.engine import LEARNING_RATE, on_error_detected, on_recovery_observed
from eris_intervention.evidence_priors import DEFAULT_ESTIMATE, initial_estimate_for
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.selector import select_intervention
from eris_intervention.types import new_learner_state

ERROR_TYPE = "phonological_substitution"  # eligible: phoneme_audio_cue, syllable_highlight
MISSING = "phoneme_audio_cue"
PRESENT = "syllable_highlight"
PRIOR = initial_estimate_for(ERROR_TYPE, MISSING)  # evidence-table value for MISSING


def _picks(matrix, error_type=ERROR_TYPE, n=50):
    rng = random.Random(0)
    return {select_intervention(error_type, matrix, epsilon=0.0, rng=rng) for _ in range(n)}


def test_pair_under_test_has_a_non_neutral_prior():
    """Guard: these tests only distinguish the evidence-prior fallback from a flat
    DEFAULT_ESTIMATE fallback if the pair's prior is not DEFAULT_ESTIMATE itself."""
    assert PRIOR != DEFAULT_ESTIMATE


def test_missing_cell_ranked_at_its_evidence_prior():
    """Missing cell = its evidence prior (0.70), so it beats a present cell just below
    that. A flat 0.5 or 0.0 fallback would let the present cell win every exploit."""
    matrix = {ERROR_TYPE: {PRESENT: PRIOR - 0.05}}
    assert _picks(matrix) == {MISSING}


def test_missing_cell_ties_with_present_cell_at_its_evidence_prior():
    """At exactly the prior value both are tied, and ties are broken randomly."""
    matrix = {ERROR_TYPE: {PRESENT: PRIOR}}
    assert _picks(matrix) == {MISSING, PRESENT}


def test_missing_cell_is_its_prior_not_favoured():
    """The fallback is the prior, not a bonus: a present cell above it still wins the
    exploit step (the missing one is still reachable via epsilon)."""
    matrix = {ERROR_TYPE: {PRESENT: PRIOR + 0.05}}
    assert _picks(matrix) == {PRESENT}


def test_missing_cell_without_evidence_row_falls_back_to_default_estimate():
    """For a pair with no evidence-table row (every omission intervention right now),
    initial_estimate_for() is DEFAULT_ESTIMATE - so the missing cell ranks at 0.5."""
    assert initial_estimate_for("omission", "paced_word_highlight") == DEFAULT_ESTIMATE
    others = {"syllable_highlight", "sentence_shortening", "spacing"}

    below = {"omission": {c: DEFAULT_ESTIMATE - 0.05 for c in others}}
    assert _picks(below, error_type="omission") == {"paced_word_highlight"}

    above = {"omission": {c: DEFAULT_ESTIMATE + 0.05 for c in others}}
    assert "paced_word_highlight" not in _picks(above, error_type="omission")


def test_stale_matrix_selects_exactly_like_a_fresh_one():
    """The audit scenario: a learner matrix saved before MISSING existed. With the same
    seed, pure exploitation must make the same choices as a fresh learner's matrix."""
    fresh = new_learner_matrix(build_shared_matrix())
    stale = deepcopy(fresh)
    del stale[ERROR_TYPE][MISSING]

    rng_fresh, rng_stale = random.Random(7), random.Random(7)
    picks_fresh = [select_intervention(ERROR_TYPE, fresh, epsilon=0.0, rng=rng_fresh)
                   for _ in range(50)]
    picks_stale = [select_intervention(ERROR_TYPE, stale, epsilon=0.0, rng=rng_stale)
                   for _ in range(50)]
    assert picks_stale == picks_fresh
    # Whichever of MISSING/PRESENT currently has the higher evidence-prior estimate wins a
    # fresh learner's pure exploit - as of the 2026-12-02 team override in evidence_priors.py
    # that's PRESENT (syllable_highlight), not the cited literature table's own rank-1 pick
    # (MISSING/phoneme_audio_cue). The point of this test is picks_stale == picks_fresh
    # above - this assertion just pins down what that common choice currently is, so a
    # future prior change doesn't silently break coverage of the stale-matrix fallback path.
    assert set(picks_stale) == {PRESENT}


def test_engine_updates_missing_cell_from_the_same_evidence_prior():
    """End to end: the selector picks the missing cell (ranked at its prior), and the
    engine's Q-update starts from that same prior."""
    state = new_learner_state()
    matrix = {ERROR_TYPE: {PRESENT: PRIOR - 0.05}}

    picked = on_error_detected(
        state, matrix, ERROR_TYPE, "item_1", epsilon=0.0, rng=random.Random(0)
    )
    assert picked == MISSING

    new_q = on_recovery_observed(state, matrix, ERROR_TYPE, "item_1", recurred=False)
    assert new_q == PRIOR + LEARNING_RATE * (1.0 - PRIOR)
    assert matrix[ERROR_TYPE][MISSING] == new_q
