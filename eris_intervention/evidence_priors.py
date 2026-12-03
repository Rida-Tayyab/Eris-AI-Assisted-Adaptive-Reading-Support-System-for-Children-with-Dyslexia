"""eris_intervention/evidence_priors.py - SCRUM-66 literature-informed starting estimates.

Source: "Intervention Evidence Table: Baseline Ranking by Error Type" (team doc, 2026).
Each (error_type, intervention_id) pair below carries the doc's rank + confidence label.
These are STARTING points only - the doc itself says almost no study compares these
interventions head-to-head, so the shared matrix is a default order, and each learner's
own copy (SCRUM-67) is expected to reorder itself as real reward data comes in (see
tests/test_vertical_slice.py for proof that it actually does).

Mapping rank+confidence -> a float in (0,1) is a judgment call, documented here so it's
auditable (cite as: "starting value X corresponds to rank Y, confidence Z in the evidence
table"):
    rank 1, Moderate-High confidence   -> 0.70
    rank 1, Low-Moderate (indirect)    -> 0.50  (indirect evidence - don't overweight it)
    rank 2, Moderate confidence        -> 0.55
    rank 3, Low-Moderate confidence    -> 0.45
    rank 1-2, Low confidence           -> 0.40  (repetition's whole table is weak evidence)
    rank 3-4, Low confidence           -> 0.35

Anything NOT listed here (no row in the evidence table at all) falls back to the neutral
DEFAULT_ESTIMATE - this is the case for every "omission" intervention right now. The
evidence table has no Omission section, so 0.5 there is an honest "we don't know yet",
not a smuggled-in claim. Flag this to the team: either find supporting literature for
omission-recovery interventions, or treat it explicitly as open for the adaptive engine
to work out from scratch (which the vertical slice test proves it CAN do - see
test_weak_responder_matrix_flips_away_from_the_prior).
"""
from typing import Dict, Optional, Tuple

# (error_type, intervention_id) -> (initial_estimate, rank, confidence_label)
EVIDENCE_PRIORS: Dict[Tuple[str, str], Tuple[float, int, str]] = {
    # 1. Phonological Substitution
    # TEAM OVERRIDE (2026-12-02): the evidence table itself ranks phoneme_audio_cue
    # (isolated target-sound playback) rank 1 and syllable_highlight rank 2 - that part
    # of the citation hasn't changed. The team decided, on pedagogical grounds, that an
    # isolated phoneme cue gives a child less to anchor a whole-word substitution error
    # to than seeing the word broken into its syllables does, and promoted
    # syllable_highlight to the rank-1 starting estimate here. This is a documented
    # departure from the cited table, not a re-reading of it - revisit once real
    # per-child recovery data (SCRUM-67's learner-specific copy) actually says which one
    # recovers errors faster.
    ("phonological_substitution", "syllable_highlight"): (0.70, 1, "Moderate (team override - literature rank 2, promoted)"),
    ("phonological_substitution", "phoneme_audio_cue"): (0.55, 2, "Moderate-High (literature rank 1, demoted by team)"),

    # 2. Visual Reversal
    ("visual_reversal", "letter_anchoring"): (0.50, 1, "Low-Moderate (indirect)"),
    ("visual_reversal", "spacing"): (0.55, 2, "Moderate"),

    # 3. Whole-Word Guessing
    ("whole_word_guessing", "morpheme_highlight"): (0.65, 1, "Moderate-High"),
    ("whole_word_guessing", "spacing"): (0.55, 2, "Moderate"),
    ("whole_word_guessing", "sentence_shortening"): (0.45, 3, "Low-Moderate"),

    # 4. Hesitation / Pause
    # (the "6-second threshold" row in the doc is the TRIGGER, not an intervention - it has
    # no entry here on purpose, it doesn't belong in the effectiveness matrix at all.)
    ("hesitation", "pronunciation_playback"): (0.70, 1, "Moderate-High"),
    ("hesitation", "syllable_highlight"): (0.55, 2, "Moderate"),
    ("hesitation", "sentence_shortening"): (0.40, 3, "Low"),
    ("hesitation", "font_size_increase"): (0.35, 4, "Low"),

    # 5. Repetition - weakest evidence in the whole table; the doc itself flags this
    # category (with Hesitation) as "safest to present as provisional".
    ("repetition", "moving_word_highlight"): (0.40, 1, "Low"),
    ("repetition", "sentence_shortening"): (0.40, 2, "Low"),

    # 6. Omission - NOT in the evidence table. No row = no claim. Every omission
    # intervention falls through to DEFAULT_ESTIMATE below until the team either finds
    # supporting literature or explicitly accepts it as unresolved-by-evidence.
}

# The ONE neutral "we don't know yet" estimate for the whole module, for pairs with no
# evidence-table row.
DEFAULT_ESTIMATE = 0.5


def initial_estimate_for(error_type: str, intervention_id: str) -> float:
    entry = EVIDENCE_PRIORS.get((error_type, intervention_id))
    return entry[0] if entry else DEFAULT_ESTIMATE


def citation_for(error_type: str, intervention_id: str) -> Optional[str]:
    """Rank + confidence label for this pair, for citing in the SDS/report. None if this
    pair has no evidence-table row (falls back to the neutral default elsewhere)."""
    entry = EVIDENCE_PRIORS.get((error_type, intervention_id))
    if not entry:
        return None
    _, rank, confidence = entry
    return f"rank {rank}, {confidence} confidence"
