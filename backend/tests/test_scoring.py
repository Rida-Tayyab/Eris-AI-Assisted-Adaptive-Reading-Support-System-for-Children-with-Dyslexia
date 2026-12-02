"""Unit tests for item scoring and the response-status model (D2-1, ASM-2). No DB, no ASR.

Every answer is scored: correct or wrong. No response is wrong, with reason no_response."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    ScoreReason,
    SpeechInput,
    SpeechWord,
    Verdict,
    is_unreliable,
    make_item_result,
    score_speech_response,
    score_tap_response,
    skill_for_task,
    summarize,
    summarize_by_skill,
    summarize_by_task,
    to_item_response_row,
)
from app.config import load_config
from app.db.enums import ResponseStatus

CFG = load_config()
NO_RESPONSE = ScoreReason.NO_RESPONSE


def speech(word="sun", *, conf=0.9, duration_ms=800, noise=False) -> SpeechInput:
    return SpeechInput(
        words=[SpeechWord(word=word, start=0.1, end=0.6, confidence=conf)],
        speech_duration_ms=duration_ms,
        noise_flag=noise,
    )


def result(
    *,
    item_id=1,
    stage_run_id=1,
    task_code="1D",
    stage_no=1,
    status=ResponseStatus.SCORED,
    correct=True,
    attempt_no=1,
    response_time_ms=1000,
    reason=None,
) -> ItemResult:
    return ItemResult(
        item_id=item_id,
        stage_run_id=stage_run_id,
        task_code=task_code,
        stage_no=stage_no,
        level=None,
        status=status,
        correct=correct if status == ResponseStatus.SCORED else None,
        response_time_ms=response_time_ms,
        attempt_no=attempt_no,
        reason=reason,
    )


def legacy(**kw) -> ItemResult:
    """A row stored before every answer was scored (old 'unscorable' status)."""
    return result(status=ResponseStatus("unscorable"), **kw)


# --- the six required cases (ASM-2) ------------------------------------------------------------


def test_correct_speech_answer():
    v = score_speech_response("sun", [], speech("sun"), CFG)
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, True, None)


def test_wrong_speech_answer():
    v = score_speech_response("sun", [], speech("sin"), CFG)
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, False, None)
    assert v.said_word == "sin"


def test_no_speech_response_is_wrong_with_reason_no_response():
    silent = SpeechInput(words=[], speech_duration_ms=0, noise_flag=False)
    v = score_speech_response("sun", [], silent, CFG)
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, False, NO_RESPONSE)


def test_correct_tap():
    v = score_tap_response("b", "b")
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, True, None)
    assert v.chosen_option == "b"


def test_wrong_tap():
    v = score_tap_response("b", "d")
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, False, None)


@pytest.mark.parametrize("chosen", [None, ""])
def test_no_tap_is_wrong_with_reason_no_response(chosen):
    v = score_tap_response("b", chosen)
    assert (v.status, v.correct, v.reason) == (ResponseStatus.SCORED, False, NO_RESPONSE)
    assert v.chosen_option is None


# --- speech scoring ----------------------------------------------------------------------------


def test_speech_exact_match_keeps_word_and_confidence():
    v = score_speech_response("sun", [], speech("sun"), CFG)
    assert v.said_word == "sun"
    assert v.asr_confidence == pytest.approx(0.9)


def test_speech_accepted_variant():
    v = score_speech_response("gray", ["grey"], speech("grey"), CFG)
    assert v.correct is True


@pytest.mark.parametrize("said", ["SUN", "  Sun ", "sun.", "Sun!", "'sun'"])
def test_speech_normalises_case_whitespace_punctuation(said):
    assert score_speech_response("sun", [], speech(said), CFG).correct is True


def test_speech_expected_word_is_also_normalised():
    assert score_speech_response("Sun", ["SUNNY."], speech("sunny"), CFG).correct is True


@pytest.mark.parametrize("duration_ms", [0, 50, 120, 299])
def test_a_short_answer_is_judged_like_any_other(duration_ms):
    """A quick correct word is correct, however short (no time limit in scoring)."""
    right = score_speech_response("at", [], speech("at", duration_ms=duration_ms), CFG)
    assert (right.status, right.correct, right.reason) == (ResponseStatus.SCORED, True, None)
    wrong = score_speech_response("at", [], speech("it", duration_ms=duration_ms), CFG)
    assert (wrong.correct, wrong.reason) == (False, None)


@pytest.mark.parametrize("conf", [0.05, 0.3, 0.99])
def test_speech_confidence_does_not_change_the_verdict(conf):
    v = score_speech_response("sun", [], speech("sun", conf=conf), CFG)
    assert (v.status, v.correct) == (ResponseStatus.SCORED, True)
    assert v.asr_confidence == pytest.approx(conf)


def test_speech_noise_flag_does_not_change_the_verdict_but_is_kept():
    right = score_speech_response("sun", [], speech("sun", noise=True), CFG)
    assert (right.correct, right.noise_flag) == (True, True)
    wrong = score_speech_response("sun", [], speech("sin", noise=True), CFG)
    assert (wrong.correct, wrong.noise_flag) == (False, True)
    assert score_speech_response("sun", [], speech("sun"), CFG).noise_flag is False


def test_a_misheard_word_with_low_confidence_is_wrong_and_keeps_its_confidence():
    """The recogniser's doubt is stored as a reliability note, not used to skip the answer."""
    v = score_speech_response("cat", [], speech("cap", conf=0.2), CFG)
    assert (v.correct, v.said_word, v.asr_confidence) == (False, "cap", pytest.approx(0.2))


def test_speech_extra_filler_word_still_matches_target():
    spoken = SpeechInput(
        words=[
            SpeechWord("um", 0.0, 0.2, 0.9),
            SpeechWord("sun", 0.3, 0.7, 0.9),
        ],
        speech_duration_ms=700,
        noise_flag=False,
    )
    v = score_speech_response("sun", [], spoken, CFG)
    assert (v.correct, v.said_word) == (True, "sun")


def said(*words) -> SpeechInput:
    """Words as (text, confidence) pairs."""
    return SpeechInput(
        words=[SpeechWord(w, 0.0, 0.5, c) for w, c in words], speech_duration_ms=900
    )


def test_speech_wrong_word_then_right_word_is_correct():
    v = score_speech_response("sun", [], said(("sin", 0.9), ("sun", 0.9)), CFG)
    assert (v.correct, v.said_word) == (True, "sun")


@pytest.mark.parametrize("words", [("sun", "sin"), ("sun", "sin", "sat")])
def test_speech_right_word_then_wrong_word_is_incorrect(words):
    v = score_speech_response("sun", [], said(*[(w, 0.9) for w in words]), CFG)
    assert (v.status, v.correct, v.said_word) == (ResponseStatus.SCORED, False, words[-1])


def test_speech_trailing_filler_is_ignored():
    v = score_speech_response("sun", [], said(("sun", 0.9), ("um", 0.9)), CFG)
    assert v.correct is True


def test_sounding_a_word_out_then_saying_it_is_correct():
    """Blending (1A): "c ... a ... t ... cat" lands on the right word."""
    spoken = said(("c", 0.9), ("a", 0.9), ("t", 0.9), ("cat", 0.9))
    v = score_speech_response("cat", [], spoken, CFG)
    assert (v.status, v.correct, v.said_word) == (ResponseStatus.SCORED, True, "cat")


def test_sounding_out_without_saying_the_word_is_wrong():
    v = score_speech_response("cat", [], said(("c", 0.9), ("a", 0.9), ("t", 0.9)), CFG)
    assert (v.correct, v.said_word, v.reason) == (False, "t", None)


@pytest.mark.parametrize("times", [2, 4, 8])
def test_repeating_the_right_word_is_correct(times):
    """Repetition is an error type for the error profile, not a wrong answer."""
    v = score_speech_response("cat", [], said(*[("cat", 0.9)] * times), CFG)
    assert v.correct is True


def test_many_words_before_the_right_one_are_not_held_against_it():
    spoken = said(*[("cat", 0.9)] * 6, ("sun", 0.9))
    assert score_speech_response("sun", [], spoken, CFG).correct is True


def test_speech_fillers_are_ignored_however_many():
    spoken = said(*[("um", 0.9)] * 5, ("sun", 0.9))
    assert score_speech_response("sun", [], spoken, CFG).correct is True


def test_speech_only_fillers_is_no_response():
    v = score_speech_response("sun", [], said(("um", 0.9), ("uh", 0.9)), CFG)
    assert (v.correct, v.reason) == (False, NO_RESPONSE)


def test_speech_filler_that_is_the_answer_is_still_judged():
    assert score_speech_response("ah", [], said(("ah", 0.9)), CFG).correct is True


def test_speech_unclear_filler_does_not_hide_a_clear_answer():
    v = score_speech_response("sun", [], said(("um", 0.05), ("sun", 0.9)), CFG)
    assert (v.correct, v.asr_confidence) == (True, pytest.approx(0.9))


# --- guessing (whole_word_guessing) -----------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "correct"),
    [(("bat", "cat", "mat", "hat"), True), (("bat", "mat"), False), (("bat", "cat", "mat"), False)],
)
def test_trying_several_different_words_is_guessing(words, correct):
    v = score_speech_response("hat", [], said(*[(w, 0.8) for w in words]), CFG)
    assert v.correct is correct
    wrong = tuple(w for w in words if w != "hat")
    assert (v.guessed_words, v.guess_confidence) == (wrong, pytest.approx(0.8))


@pytest.mark.parametrize(
    "words",
    [
        ("c", "a", "t", "cat"),  # sounding out
        ("ca", "at", "cat"),  # pieces of the word
        ("cat", "cat", "cat"),  # repetition
        ("cot", "cat"),  # one wrong word, then corrected
        ("cot", "cot", "cat"),  # the same wrong word twice is one try
        ("um", "uh", "cat"),  # fillers
        ("dog",),  # one wrong word
    ],
)
def test_sounding_out_repeating_and_self_correcting_are_not_guessing(words):
    v = score_speech_response("cat", [], said(*[(w, 0.9) for w in words]), CFG)
    assert (v.guessed_words, v.guess_confidence) == ((), None)


def test_an_accepted_variant_is_not_a_wrong_try():
    v = score_speech_response("colour", ["color"], said(("color", 0.9), ("colour", 0.9)), CFG)
    assert v.guessed_words == ()


def test_the_guessing_threshold_comes_from_config():
    cfg = {**CFG, "guessing": {**CFG["guessing"], "min_distinct_wrong_words": 3}}
    spoken = said(("bat", 0.9), ("mat", 0.9), ("hat", 0.9))
    assert score_speech_response("hat", [], spoken, cfg).guessed_words == ()
    assert score_speech_response("hat", [], spoken, CFG).guessed_words == ("bat", "mat")


# --- reliability notes -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("conf", "noise", "expected"),
    [(0.9, False, False), (0.2, False, True), (0.9, True, True), (None, False, False)],
)
def test_noisy_or_low_confidence_answers_are_unreliable(conf, noise, expected):
    r = result(correct=False)
    r = ItemResult(**{**r.__dict__, "asr_confidence": conf, "noise_flag": noise})
    assert is_unreliable(r, CFG) is expected


def test_an_old_unscored_row_is_never_unreliable():
    r = legacy()
    r = ItemResult(**{**r.__dict__, "noise_flag": True})
    assert is_unreliable(r, CFG) is False


# --- which result counts -----------------------------------------------------------------------


def test_an_old_unscored_row_is_kept_out_of_the_score():
    s = summarize([legacy(attempt_no=1), result(correct=True, attempt_no=2)])
    assert (s.n_scorable, s.n_correct, s.n_unscorable) == (1, 1, 0)
    assert s.score == 1.0


def test_only_old_unscored_rows_give_no_score():
    s = summarize([legacy(attempt_no=1), legacy(attempt_no=2)])
    assert (s.n_scorable, s.n_unscorable) == (0, 1)
    assert s.score is None


def test_attempt_order_in_input_does_not_matter():
    assert summarize([result(correct=False, attempt_no=2), legacy()]).n_scorable == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_later_stage_run_counts_whatever_the_input_order(reverse):
    rs = [result(stage_run_id=1, correct=True), result(stage_run_id=2, correct=False)]
    s = summarize(rs[::-1] if reverse else rs)
    assert (s.n_scorable, s.score) == (1, 0.0)


@pytest.mark.parametrize("reverse", [False, True])
def test_an_old_unscored_row_does_not_replace_a_scored_answer(reverse):
    rs = [result(stage_run_id=1, correct=True), legacy(stage_run_id=2)]
    s = summarize(rs[::-1] if reverse else rs)
    assert (s.n_scorable, s.n_correct, s.n_unscorable) == (1, 1, 0)


def test_no_response_counts_as_a_wrong_answer_in_the_score():
    rs = [
        result(item_id=1, correct=True),
        result(item_id=2, correct=False, reason=NO_RESPONSE),
    ]
    s = summarize(rs)
    assert (s.n_scorable, s.n_correct, s.n_unscorable, s.score) == (2, 1, 0, 0.5)


# --- skill mapping -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("task", "skill"),
    [
        ("1A", "blending"),
        ("1B", "segmenting"),
        ("1C", "letter_sound"),
        ("1D", "simple_decoding"),
        ("1E", "letter_identification"),
        ("2A", "sight_word"),
        ("2B", "sight_word"),
        ("2C", "sight_word"),
        ("2D", "sight_word"),
        ("2E", "nonword"),
        ("S3", "connected_text"),
        ("S5", "comprehension"),
    ],
)
def test_skill_for_task(task, skill):
    assert skill_for_task(task, CFG) == skill


def test_skill_for_unknown_task_raises():
    with pytest.raises(ValueError, match="9Z"):
        skill_for_task("9Z", CFG)


def test_stage1_task_codes_in_config_are_all_mapped():
    for code in CFG["stage1"]["task_order"]:
        assert skill_for_task(code, CFG) == CFG["stage1"]["task_skill"][code]


def test_stage1_skill_names_follow_the_config():
    cfg = {"stage1": {"task_skill": {"1A": "renamed"}}}
    assert skill_for_task("1A", cfg) == "renamed"



# --- summarize ---------------------------------------------------------------------------------


def test_summarize_mixed_results():
    rs = [
        result(item_id=1, correct=True, response_time_ms=1000),
        result(item_id=2, correct=False, response_time_ms=3000),
        result(item_id=3, correct=False, reason=NO_RESPONSE, response_time_ms=None),
        legacy(item_id=4),
        result(item_id=5, correct=True, response_time_ms=2000),
    ]
    s = summarize(rs)
    assert s.n_scorable == 4
    assert s.n_correct == 2
    assert s.n_unscorable == 1
    assert s.score == pytest.approx(2 / 4)
    assert s.mean_response_time_ms == pytest.approx(2000)


def test_summarize_zero_scorable_gives_none_not_zero():
    s = summarize([legacy(item_id=1), legacy(item_id=2, response_time_ms=None)])
    assert s.n_scorable == 0
    assert s.score is None
    assert s.mean_response_time_ms is None


def test_summarize_empty():
    s = summarize([])
    assert (s.n_scorable, s.n_unscorable) == (0, 0)
    assert s.score is None


def test_summarize_all_wrong_scores_zero_not_none():
    s = summarize([result(item_id=1, correct=False), result(item_id=2, correct=False)])
    assert s.score == 0.0


def test_summarize_ignores_missing_times_in_the_mean():
    s = summarize(
        [
            result(item_id=1, response_time_ms=1000),
            result(item_id=2, response_time_ms=None),
        ]
    )
    assert s.mean_response_time_ms == pytest.approx(1000)


def test_summarize_by_task_code():
    rs = [
        result(item_id=1, task_code="1A", correct=True),
        result(item_id=2, task_code="1A", correct=False),
        result(item_id=3, task_code="1B", correct=True),
        result(item_id=4, task_code="1C", correct=False, reason=NO_RESPONSE),
    ]
    by = summarize_by_task(rs)
    assert set(by) == {"1A", "1B", "1C"}
    assert by["1A"].score == pytest.approx(0.5)
    assert by["1B"].score == 1.0
    assert (by["1C"].score, by["1C"].n_scorable) == (0.0, 1)


def test_summarize_by_skill_groups_sight_word_levels():
    rs = [
        result(item_id=1, task_code="2A", stage_no=2, correct=True),
        result(item_id=2, task_code="2B", stage_no=2, correct=False),
        result(item_id=3, task_code="2D", stage_no=2, correct=True),
        result(item_id=4, task_code="2E", stage_no=2, correct=True),
    ]
    by = summarize_by_skill(rs, CFG)
    assert set(by) == {"sight_word", "nonword"}
    assert by["sight_word"].n_scorable == 3
    assert by["sight_word"].score == pytest.approx(2 / 3)
    assert by["nonword"].score == 1.0


def test_dedup_applies_within_groups():
    first = legacy(item_id=7, task_code="1A")
    second = result(item_id=7, task_code="1A", correct=True, attempt_no=2)
    by = summarize_by_task([first, second])
    assert (by["1A"].n_scorable, by["1A"].n_unscorable) == (1, 0)


# --- ItemResult construction and row mapping ---------------------------------------------------


def test_make_item_result_from_scored_verdict():
    v = score_tap_response("b", "d")
    r = make_item_result(
        v, item_id=3, stage_run_id=1, task_code="1B", stage_no=1, level=None,
        response_time_ms=900, attempt_no=1
    )
    assert r.status == ResponseStatus.SCORED
    assert r.correct is False
    assert r.chosen_option == "d"
    assert r.item_id == 3


def test_make_item_result_keeps_the_no_response_reason():
    r = make_item_result(
        score_tap_response("b", None), item_id=3, stage_run_id=1, task_code="1B", stage_no=1,
        level=None, response_time_ms=None,
    )
    assert (r.status, r.correct, r.reason) == (ResponseStatus.SCORED, False, NO_RESPONSE)


def test_item_result_correct_must_be_none_unless_scored():
    with pytest.raises(ValueError, match="correct"):
        ItemResult(
            item_id=1,
            stage_run_id=1,
            task_code="1D",
            stage_no=1,
            level=None,
            status=ResponseStatus("unscorable"),
            correct=False,
            response_time_ms=None,
            attempt_no=1,
        )


def test_item_result_scored_requires_a_verdict():
    with pytest.raises(ValueError, match="correct"):
        ItemResult(
            item_id=1,
            stage_run_id=1,
            task_code="1D",
            stage_no=1,
            level=None,
            status=ResponseStatus.SCORED,
            correct=None,
            response_time_ms=None,
            attempt_no=1,
        )


@pytest.mark.parametrize("correct", [True, None])
def test_a_reason_needs_a_wrong_answer(correct):
    with pytest.raises(ValueError, match="reason"):
        result(correct=correct, reason=NO_RESPONSE, status=(
            ResponseStatus.SCORED if correct else ResponseStatus("unscorable")
        ))


@pytest.mark.parametrize("status", ["unscorable", "skipped"])
def test_old_statuses_still_load(status):
    """Rows stored before every answer was scored keep loading (no migration)."""
    r = result(status=ResponseStatus(status))
    assert (r.status.value, r.correct) == (status, None)


def test_row_for_scored_speech_response():
    v = score_speech_response("sun", [], speech("sun"), CFG)
    r = make_item_result(
        v, item_id=5, stage_run_id=1, task_code="1D", stage_no=1, level=None,
        response_time_ms=1200, attempt_no=1
    )
    row = to_item_response_row(
        r, asr_provenance={"asr_model": "test-asr", "pipeline_version": "0.0"}
    )
    assert row["stage_run_id"] == 1
    assert row["item_id"] == 5
    assert row["status"] == ResponseStatus.SCORED
    assert row["correct"] is True
    assert row["response_time_ms"] == 1200
    assert row["attempt_no"] == 1
    assert row["asr_json"]["said_word"] == "sun"
    assert row["asr_json"]["asr_model"] == "test-asr"
    assert row["asr_json"]["pipeline_version"] == "0.0"
    assert row["asr_json"]["asr_confidence"] == pytest.approx(0.9)
    assert "noise_flag" not in row["asr_json"]  # stored only when set
    assert row["events_json"] is None


def test_row_keeps_the_noise_flag_as_a_reliability_note():
    v = score_speech_response("sun", [], speech("sun", noise=True), CFG)
    r = make_item_result(
        v, item_id=5, stage_run_id=1, task_code="1D", stage_no=1, level=None,
        response_time_ms=1200,
    )
    assert r.noise_flag is True
    row = to_item_response_row(r, asr_provenance={"asr_model": "m", "pipeline_version": "0"})
    assert (row["correct"], row["asr_json"]["noise_flag"]) == (True, True)


def test_row_for_no_speech_is_wrong_with_reason_in_events_json():
    silent = SpeechInput(words=[], speech_duration_ms=0)
    r = make_item_result(
        score_speech_response("sun", [], silent, CFG), item_id=5, stage_run_id=1,
        task_code="1D", stage_no=1, level=None, response_time_ms=None,
    )
    row = to_item_response_row(r)
    assert (row["status"], row["correct"]) == (ResponseStatus.SCORED, False)
    assert row["events_json"] == {"reason": "no_response"}
    assert row["asr_json"] is None  # nothing was heard, so no ASR data or provenance needed


def test_row_for_tap_response_has_no_asr_json():
    r = make_item_result(
        score_tap_response("b", "d"),
        item_id=2,
        stage_run_id=1,
        task_code="1B",
        stage_no=1,
        level=None,
        response_time_ms=700,
        attempt_no=1,
    )
    row = to_item_response_row(r)
    assert row["asr_json"] is None
    assert row["events_json"]["chosen_option"] == "d"


def test_row_keeps_a_non_core_pool_so_the_state_machine_limits_survive_storage():
    r = make_item_result(
        score_tap_response("b", "b"),
        item_id=2,
        stage_run_id=1,
        task_code="1B",
        stage_no=1,
        level=None,
        response_time_ms=700,
        pool=ItemPool.EXTRA,
    )
    assert to_item_response_row(r)["events_json"]["pool"] == "extra"


def test_row_for_no_tap_is_scored_wrong_and_needs_no_provenance():
    r = make_item_result(
        score_tap_response("b", None),
        item_id=2,
        stage_run_id=1,
        task_code="1B",
        stage_no=1,
        level=None,
        response_time_ms=None,
        attempt_no=1,
    )
    row = to_item_response_row(r)
    assert (row["status"], row["correct"]) == (ResponseStatus.SCORED, False)
    assert row["events_json"] == {"reason": "no_response"}
    assert row["asr_json"] is None


def test_row_with_asr_data_but_no_provenance_is_rejected():
    v = score_speech_response("sun", [], speech("sun"), CFG)
    r = make_item_result(
        v, item_id=5, stage_run_id=1, task_code="1D", stage_no=1, level=None,
        response_time_ms=1, attempt_no=1
    )
    with pytest.raises(ValueError, match="asr_model"):
        to_item_response_row(r)


def test_row_keys_match_item_responses_columns():
    from app.db.models import ItemResponse

    r = make_item_result(
        score_tap_response("b", "b"),
        item_id=2,
        stage_run_id=1,
        task_code="1B",
        stage_no=1,
        level=None,
        response_time_ms=700,
        attempt_no=1,
    )
    columns = {c.name for c in ItemResponse.__table__.columns}
    assert set(to_item_response_row(r)) <= columns


# --- module boundary ---------------------------------------------------------------------------


def test_scoring_imports_no_database_or_speech_layer():
    code = (
        "import sys; import app.assessment.scoring; "
        "bad = [m for m in sys.modules if m.split('.')[0] in "
        "('sqlalchemy', 'psycopg', 'torch', 'transformers', 'whisper', 'requests', 'httpx')]; "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    backend_dir = str(Path(__file__).resolve().parents[1])
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": backend_dir},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_verdict_is_plain_data():
    v = Verdict(status=ResponseStatus.SCORED, correct=False)
    assert v.reason is None
