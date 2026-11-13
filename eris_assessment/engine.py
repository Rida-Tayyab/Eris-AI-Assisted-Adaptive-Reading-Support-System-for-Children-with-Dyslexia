"""eris_assessment/engine.py - administers a battery of literacy sub-tasks and builds a
SkillProfile, for use before an intervention/reading-session is chosen.

Shares model singletons with the reading-session pipeline via eris.models / eris.service -
running an AssessmentEngine and a ReadingSession in the same process loads Pasketti/Nemotron
once, not twice.
"""
from . import nonword, scorers
from .types import SkillProfile


class AssessmentEngine:
    def __init__(self):
        self.profile = SkillProfile()

    # ---- audio-based tasks ----
    def administer_blending(self, audio_16k, expected_word, item_id, response_time_ms=None):
        self.profile.add(scorers.score_blending(audio_16k, expected_word, item_id, response_time_ms))

    def administer_segmenting(self, audio_16k, target_word, item_id, response_time_ms=None):
        self.profile.add(scorers.score_segmenting(audio_16k, target_word, item_id, response_time_ms))

    def administer_letter_sound(self, audio_16k, letter, item_id, response_time_ms=None):
        self.profile.add(scorers.score_letter_sound(audio_16k, letter, item_id, response_time_ms))

    def administer_sight_word(self, audio_16k, word, item_id, level=None, response_time_ms=None):
        self.profile.add(scorers.score_sight_word(audio_16k, word, item_id, level, response_time_ms))

    def administer_nonword(self, audio_16k, nonword_text, item_id, response_time_ms=None):
        # routed to nonword.py, not scorers.py - this is the function with the structural
        # guarantee that no word-branch ASR is ever consulted.
        self.profile.add(nonword.score_nonword(audio_16k, nonword_text, item_id, response_time_ms))

    def administer_connected_text(self, audio_16k, passage_text, item_id):
        self.profile.add(scorers.score_connected_text(audio_16k, passage_text, item_id))

    def administer_fluency(self, audio_16k, passage_text, item_id, grade_wpm_benchmark, long_pause_s=1.0):
        self.profile.add(
            scorers.score_fluency(audio_16k, passage_text, item_id, grade_wpm_benchmark, long_pause_s)
        )

    # ---- app-side tasks (no audio/model involved) ----
    def record_letter_identification(self, letter_shown, letter_tapped, item_id, response_time_ms=None):
        self.profile.add(
            scorers.score_letter_identification(letter_shown, letter_tapped, item_id, response_time_ms)
        )

    def record_comprehension(self, question_type, correct, item_id, response_time_ms=None):
        self.profile.add(scorers.score_comprehension(question_type, correct, item_id, response_time_ms))

    # ---- output ----
    def finalize(self):
        """Returns the per-skill summary table (accuracy, mean RT, levels passed, error
        breakdowns, etc.) that feeds the intervention/skill-profile decision downstream."""
        return self.profile.summary()
