"""eris_intervention/simulation.py - SCRUM-106: synthetic learners for proving the loop
works end-to-end before any real child's data exists.

A SyntheticLearner has HIDDEN true recovery probabilities per (error_type,
intervention_id) - the engine never sees these, it only observes recurred/not-recurred
outcomes sampled from them. The point of the vertical-slice test is: after enough trials,
the learner's matrix estimates should move toward these hidden true values, and the
selector should increasingly prefer whichever intervention actually has the highest
hidden probability for THAT learner - not just whichever the shared evidence-prior
happened to favor.
"""
import random
from typing import Dict, Optional

from .eligibility import ELIGIBLE_INTERVENTIONS


class SyntheticLearner:
    def __init__(
        self,
        true_effectiveness: Dict[str, Dict[str, float]],
        rng: Optional[random.Random] = None,
    ):
        self.true_effectiveness = true_effectiveness
        self.rng = rng or random.Random()

    def observe_recovery(self, error_type: str, intervention_id: str) -> bool:
        """Returns True if the error RECURRED (bad outcome), sampled from this learner's
        hidden true recovery probability for this (error_type, intervention_id) pair."""
        p_recover = self.true_effectiveness.get(error_type, {}).get(intervention_id, 0.5)
        return self.rng.random() >= p_recover  # True = did NOT recover (recurred)


def _full_matrix(
    overrides: Dict[str, Dict[str, float]],
    default: float = 0.3,
) -> Dict[str, Dict[str, float]]:
    """Fills every eligible (error_type, intervention_id) pair with `default`, then layers
    `overrides` on top - so a scenario only has to state what's special about it, not
    repeat the whole eligibility table."""
    matrix = {
        error_type: {intervention_id: default for intervention_id in interventions}
        for error_type, interventions in ELIGIBLE_INTERVENTIONS.items()
    }
    for error_type, interventions in overrides.items():
        matrix.setdefault(error_type, {}).update(interventions)
    return matrix


def scenario_strong_responder(rng: Optional[random.Random] = None) -> SyntheticLearner:
    """A learner who responds very well to the literature's rank-1 picks and poorly to
    everything else - the "the evidence priors were right for this child" case."""
    true_effectiveness = _full_matrix({
        "phonological_substitution": {"phoneme_audio_cue": 0.85, "syllable_highlight": 0.20},
        "whole_word_guessing": {
            "morpheme_highlight": 0.80, "spacing": 0.25, "sentence_shortening": 0.20,
        },
        "hesitation": {
            "pronunciation_playback": 0.85, "syllable_highlight": 0.25,
            "sentence_shortening": 0.20, "font_size_increase": 0.15,
        },
    }, default=0.25)
    return SyntheticLearner(true_effectiveness, rng)


def scenario_weak_responder(rng: Optional[random.Random] = None) -> SyntheticLearner:
    """A learner for whom the literature's rank-1 picks do NOT work well, but a
    lower-ranked alternative does - the "personalization actually matters" case. If the
    vertical slice can eventually find THIS learner's real best intervention despite the
    prior pointing elsewhere, the loop is adapting, not just repeating the literature."""
    true_effectiveness = _full_matrix({
        "phonological_substitution": {"phoneme_audio_cue": 0.20, "syllable_highlight": 0.80},
        "whole_word_guessing": {
            "morpheme_highlight": 0.20, "spacing": 0.75, "sentence_shortening": 0.30,
        },
        "hesitation": {
            "pronunciation_playback": 0.20, "syllable_highlight": 0.80,
            "sentence_shortening": 0.25, "font_size_increase": 0.20,
        },
    }, default=0.25)
    return SyntheticLearner(true_effectiveness, rng)
