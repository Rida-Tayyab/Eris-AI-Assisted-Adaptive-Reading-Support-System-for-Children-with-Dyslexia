"""eris_assessment/scorers.py - one scoring function per skill, other than nonword decoding
(which lives in nonword.py because of its structural no-word-ASR constraint).

Each function reuses the SAME model singletons as the reading-session pipeline
(eris.models / eris.service) rather than loading anything of its own, so an assessment and a
reading session in the same process share warm models.
"""
from eris import models, phone_branch, service
from eris.assessment_config import guessing_min_distinct_wrong_words, letter_sound_rule
from eris.classifier import phones_all_said, raw_reference_phones
from eris.letter_sounds import LETTER_SOUNDS, said_only_the_sound
from eris.pipeline import (  # reuse the existing pipeline helpers, don't reimplement them
    count_self_corrections,
    norm_word,
)

from .types import TaskResult

# ---------------------------------------------------------------------------
# 1A - Blending: child hears sounds played separately, says the blended real word.
# Real lexical target -> word branch is correct here (we WANT the LM to recognize real words).
# ---------------------------------------------------------------------------
def score_blending(audio_16k, expected_word: str, item_id: str, response_time_ms: float = None) -> TaskResult:
    word_asr = models.load_nemotron()
    asr = word_asr.transcribe_words(audio_16k)
    heard = (asr.get("text") or "").strip()
    correct = norm_word(heard) == norm_word(expected_word)
    return TaskResult(
        task_id="1A", skill="blending", item=expected_word, correct=correct,
        response_time_ms=response_time_ms,
        # words: the recogniser's timed words, from the same run (ASM-8 converts them for the API)
        evidence={"heard": heard, "words": asr.get("words", []), "asr_model": asr.get("model")},
        scoring_source="word_branch",
    )


# ---------------------------------------------------------------------------
# 1B - Segmenting: child says the individual sounds in a word (phonemic awareness).
# No lexicon involved on the production side -> phone branch only.
# Approximates "sounds produced" as the count of non-blank, non-tolerated phone events;
# compares against the number of phones the target word should decompose into.
# ---------------------------------------------------------------------------
def score_segmenting(audio_16k, target_word: str, item_id: str, response_time_ms: float = None) -> TaskResult:
    pasketti = models.load_pasketti()
    report = phone_branch.run_pasketti_eris(
        audio_16k, target_word, item_id, **pasketti, save_report=False, verbose=False,
    )
    events = report["phone_events"]
    # Each expected sound gets a category; one judged an error_candidate was not said (a wrong
    # sound, or another word). Alignment has no idea of pauses, so this checks that the word's
    # sounds were said, not that they were said apart: "cat" said whole passes too.
    expected_count = len(events)
    produced_count = sum(1 for e in events if e["category"] != "error_candidate")
    correct = phones_all_said(events)
    return TaskResult(
        task_id="1B", skill="segmenting", item=target_word, correct=correct,
        response_time_ms=response_time_ms,
        signals={"expected_phone_count": expected_count, "produced_phone_count": produced_count},
        evidence={"phone_events": events},
        scoring_source="phone_branch",
    )


# ---------------------------------------------------------------------------
# 1C - Letter-sound knowledge: child sees a letter, says its sound.
# Isolated phoneme, not a real word -> phone branch only, same reasoning as nonwords.
# ---------------------------------------------------------------------------


def score_letter_sound(audio_16k, letter: str, item_id: str, response_time_ms: float = None) -> TaskResult:
    expected_phone = LETTER_SOUNDS.get(letter.lower())
    if expected_phone is None:
        raise ValueError(f"no expected sound registered for letter {letter!r}; add it to LETTER_SOUNDS")

    pasketti = models.load_pasketti()
    # Pass reference_is_raw_phones=True to skip eSpeak and align directly against the IPA phone
    report = phone_branch.run_pasketti_eris(
        audio_16k, expected_phone, item_id, **pasketti, save_report=False, verbose=False,
        reference_is_raw_phones=True,
    )
    events = report["phone_events"]
    # The alignment only scores the expected phone and ignores every other sound, so on its own
    # it passes "em" for m and "moon" too. The sound must also be all that was heard, apart from
    # a short vowel after it (assessment_config.json letter_sound).
    heard = report["heard_phones"]
    vowels_after, max_vowels_after = letter_sound_rule()
    only_the_sound = said_only_the_sound(heard, raw_reference_phones(expected_phone),
                                         vowels_after, max_vowels_after)
    correct = (bool(events) and events[0]["category"] in ("match", "tolerated_equivalent")
               and only_the_sound)
    return TaskResult(
        task_id="1C", skill="letter_sound", item=letter, correct=correct,
        response_time_ms=response_time_ms,
        signals={"expected_phone": expected_phone, "only_the_sound": only_the_sound},
        evidence={"phone_events": events, "heard_phones": heard},
        scoring_source="phone_branch",
    )


# ---------------------------------------------------------------------------
# 1D / 2A-2D - Sight-word reading: real words, same fused pipeline as reading sessions.
# ---------------------------------------------------------------------------
def score_sight_word(audio_16k, word: str, item_id: str, level=None, response_time_ms: float = None) -> TaskResult:
    result = service.assess(audio_16k, word, item_id)
    word_events = result["word_events"]
    correct = bool(word_events) and word_events[0]["status"] == "correct"
    # A wrong word followed by the right one (not a repetition): see count_self_corrections.
    self_corrections = count_self_corrections(
        word_events, result.get("extra_words", []), guessing_min_distinct_wrong_words()
    )
    return TaskResult(
        task_id="1D", skill="sight_word", item=word, correct=correct,
        response_time_ms=response_time_ms,
        signals={"level": level, "self_corrections": self_corrections},
        # Everything else the backend stores comes from this same run (ASM-8): the timed words
        # in the order said, the extra words and the error candidates.
        evidence={
            "word_events": word_events,
            "asr_words": (result.get("asr") or {}).get("words", []),
            "extra_words": result.get("extra_words", []),
            "candidate_errors": result.get("candidate_errors", []),
            "asr_model": (result.get("asr") or {}).get("model"),
        },
        scoring_source="fused",
    )


# ---------------------------------------------------------------------------
# S3 - Connected-text accuracy: reuse the main reading pipeline, just summarized differently.
# ---------------------------------------------------------------------------
def score_connected_text(audio_16k, passage_text: str, item_id: str) -> TaskResult:
    # The one model run for a passage (ASM-7): Stage 4 speed and pauses, self-corrections and
    # the error candidates are all worked out from this evidence, never from a second run.
    result = service.assess(audio_16k, passage_text, item_id)
    s = result["summary"]
    accuracy_pct = round(100 * s["words_correct"] / max(1, s["reference_words"]), 2)
    return TaskResult(
        task_id="S3", skill="connected_text", item=item_id,
        signals={"accuracy_pct": accuracy_pct, "words_read": s["reference_words"], "wer": s["wer"]},
        evidence={
            "word_events": result["word_events"],
            "extra_words": result.get("extra_words", []),
            "candidate_errors": result.get("candidate_errors", []),
            "asr_model": (result.get("asr") or {}).get("model"),
        },
        scoring_source="fused",
    )


# ---------------------------------------------------------------------------
# S3 - Fluency: WPM vs. grade benchmark + hesitation/pause count, from the same passage read.
# Reuses word_events[i]['pause_before_s'], already computed by the existing fusion pipeline.
# ---------------------------------------------------------------------------
def score_fluency(audio_16k, passage_text: str, item_id: str, grade_wpm_benchmark: float,
                   long_pause_s: float = 1.0) -> TaskResult:
    result = service.assess(audio_16k, passage_text, item_id)
    word_events = result["word_events"]
    duration_s = len(audio_16k) / 16000.0
    wpm = round(60.0 * len(word_events) / max(duration_s, 1e-6), 1)
    long_pauses = sum(
        1 for e in word_events
        if e.get("pause_before_s") is not None and e["pause_before_s"] >= long_pause_s
    )
    return TaskResult(
        task_id="S3", skill="fluency", item=item_id,
        signals={
            "wpm": wpm,
            "grade_benchmark_wpm": grade_wpm_benchmark,
            "wpm_vs_benchmark": round(wpm - grade_wpm_benchmark, 1),
            "long_pause_count": long_pauses,
        },
        evidence={"word_events": word_events},
        scoring_source="fused",
    )


# ---------------------------------------------------------------------------
# 1E - Letter identification: a UI tap, not audio. The app scores it; this just wraps the
# event into the same TaskResult schema so the profile builder treats every task uniformly.
# ---------------------------------------------------------------------------
def score_letter_identification(letter_shown: str, letter_tapped: str, item_id: str,
                                 response_time_ms: float = None) -> TaskResult:
    correct = letter_shown.lower() == letter_tapped.lower()
    return TaskResult(
        task_id="1E", skill="letter_id", item=letter_shown, correct=correct,
        response_time_ms=response_time_ms,
        signals={"letter_tapped": letter_tapped},
        scoring_source="ui_event",
    )


# ---------------------------------------------------------------------------
# S5 - Comprehension: app-side quiz scoring, no audio/model involvement.
# ---------------------------------------------------------------------------
def score_comprehension(question_type: str, correct: bool, item_id: str,
                         response_time_ms: float = None) -> TaskResult:
    return TaskResult(
        task_id="S5", skill="comprehension", item=item_id, correct=correct,
        response_time_ms=response_time_ms,
        signals={"question_type": question_type},
        scoring_source="app_quiz",
    )
