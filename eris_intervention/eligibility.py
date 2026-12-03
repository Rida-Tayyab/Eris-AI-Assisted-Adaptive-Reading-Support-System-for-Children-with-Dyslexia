"""eris_intervention/eligibility.py - minimal deterministic pedagogy filter.

Updated against "Intervention Evidence Table: Baseline Ranking by Error Type" (team doc).
The eligible-intervention lists below now match what that literature review actually
ranked per error type - several ids changed from the original proposal-§5.6 placeholder
list because the evidence table ranks different interventions than it guessed:
  - phonological_substitution gained "phoneme_audio_cue" (its rank-1 intervention; the
    placeholder list only had the rank-2 one, syllable_highlight).
  - hesitation's list is now "pronunciation_playback"/"syllable_highlight"/
    "sentence_shortening"/"font_size_increase" (the doc's actual ranked order) -
    "paced_word_highlight" and "spacing" had no supporting evidence for hesitation.
  - repetition's list is now just "moving_word_highlight"/"sentence_shortening" (the
    doc's only two ranked interventions for repetition) - same removals as above.
  - omission has NO row in the evidence table at all. Its list below is left as the old
    placeholder (unsupported by evidence) - flag this gap to the team rather than
    silently treating it as validated. SCRUM-73/74 is the formal deliverable for
    extending this mapping (learner-context conditions, exclusion rules, behavior when
    nothing is eligible) - this file is the STARTER version it builds on, not a
    replacement for that task.
"""
from typing import Dict, List

# error_type -> list of pedagogically eligible intervention ids.
ELIGIBLE_INTERVENTIONS: Dict[str, List[str]] = {
    # Order here matches evidence_priors.py's current starting rank (syllable_highlight
    # first per the 2026-12-02 team override, not the cited table's own rank-1 pick -
    # see the note in evidence_priors.py for why). Ties/initial selection are not broken
    # by this list's order (selector.py breaks them randomly), so this ordering is
    # documentation only, kept consistent with the priors on purpose.
    "phonological_substitution": ["syllable_highlight", "phoneme_audio_cue"],
    "visual_reversal": ["letter_anchoring", "spacing"],
    "whole_word_guessing": ["morpheme_highlight", "spacing", "sentence_shortening"],
    "hesitation": ["pronunciation_playback", "syllable_highlight", "sentence_shortening", "font_size_increase"],
    "repetition": ["moving_word_highlight", "sentence_shortening"],
    # TODO(team): no evidence-table row for omission yet - provisional/unranked.
    "omission": ["syllable_highlight", "sentence_shortening", "paced_word_highlight", "spacing"],
}


def eligible_interventions_for(error_type: str) -> List[str]:
    """Returns the eligible intervention ids for one error type, or [] if the error type
    is unknown - callers should treat an empty list as 'no eligible intervention' (SCRUM-73/74
    will define the full behavior for that case), not as an error."""
    return list(ELIGIBLE_INTERVENTIONS.get(error_type, []))
