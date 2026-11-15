from . import nonword, scorers
from .types import SkillProfile

class AssessmentEngine:
    def __init__(self):
        self.profile = SkillProfile()

    # ---- audio-based tasks ----
    def administer_blending(self, audio_16k, expected_word, item_id, response_time_ms=None):
        result = scorers.score_blending(audio_16k, expected_word, item_id, response_time_ms)
        self.profile.add(result)
        return result

    def administer_segmenting(self, audio_16k, target_word, item_id, response_time_ms=None):
        result = scorers.score_segmenting(audio_16k, target_word, item_id, response_time_ms)
        self.profile.add(result)
        return result

    def administer_letter_sound(self, audio_16k, letter, item_id, response_time_ms=None):
        result = scorers.score_letter_sound(audio_16k, letter, item_id, response_time_ms)
        self.profile.add(result)
        return result

    def administer_sight_word(self, audio_16k, word, item_id, level=None, response_time_ms=None):
        result = scorers.score_sight_word(audio_16k, word, item_id, level, response_time_ms)
        self.profile.add(result)
        return result

    def administer_nonword(self, audio_16k, nonword_text, item_id, response_time_ms=None):
        result = nonword.score_nonword(audio_16k, nonword_text, item_id, response_time_ms)
        self.profile.add(result)
        return result

    def administer_connected_text(self, audio_16k, passage_text, item_id):
        result = scorers.score_connected_text(audio_16k, passage_text, item_id)
        self.profile.add(result)
        return result

    def administer_fluency(self, audio_16k, passage_text, item_id, grade_wpm_benchmark, long_pause_s=1.0):
        result = scorers.score_fluency(audio_16k, passage_text, item_id, grade_wpm_benchmark, long_pause_s)
        self.profile.add(result)
        return result

    # ---- app-side tasks (no audio/model involved) ----
    def record_letter_identification(self, letter_shown, letter_tapped, item_id, response_time_ms=None):
        result = scorers.score_letter_identification(letter_shown, letter_tapped, item_id, response_time_ms)
        self.profile.add(result)
        return result

    def record_comprehension(self, question_type, correct, item_id, response_time_ms=None):
        result = scorers.score_comprehension(question_type, correct, item_id, response_time_ms)
        self.profile.add(result)
        return result

    # ---- output ----
    def finalize(self):
        return self.profile.summary()