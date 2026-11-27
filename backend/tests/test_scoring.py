"""Unit tests for item scoring and the response-status model (D2-1). No DB, no ASR."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    SpeechInput,
    SpeechWord,
    UnscorableReason,
    Verdict,
    make_item_result,
    score_speech_response,
    score_tap_response,
    should_retry,
    skill_for_task,
    summarize,
    summarize_by_skill,
    summarize_by_task,
    to_item_response_row,
)
from app.config import load_config
from app.db.enums import ResponseStatus

CFG = load_config()
MIN_CONF = CFG["asr"]["min_confidence"]
MIN_MS = CFG["asr"]["min_audio_ms"]
MAX_RETRIES = CFG["stage1"]["max_retries_per_item"]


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
        unscorable_reason=reason,
    )


# --- tap scoring -------------------------------------------------------------------------------


def test_tap_correct():
    v = score_tap_response("b", "b")
    assert (v.status, v.correct) == (ResponseStatus.SCORED, True)
    assert v.chosen_option == "b"


def test_tap_wrong_is_scored_incorrect():
    v = score_tap_response("b", "d")
    assert (v.status, v.correct) == (ResponseStatus.SCORED, False)


@pytest.mark.parametrize("chosen", [None, ""])
def test_tap_no_choice_is_skipped(chosen):
    v = score_tap_response("b", chosen)
    assert v.status == ResponseStatus.SKIPPED
    assert v.correct is None
    assert v.unscorable_reason is None


# --- speech scoring ----------------------------------------------------------------------------


def test_speech_exact_match():
    v = score_speech_response("sun", [], speech("sun"), CFG)
    assert (v.status, v.correct) == (ResponseStatus.SCORED, True)
    assert v.said_word == "sun"
    assert v.asr_confidence == pytest.approx(0.9)


def test_speech_accepted_variant():
    v = score_speech_response("gray", ["grey"], speech("grey"), CFG)
    assert v.correct is True


def test_speech_wrong_word_is_incorrect_not_unscorable():
    v = score_speech_response("sun", [], speech("sin"), CFG)
    assert (v.status, v.correct) == (ResponseStatus.SCORED, False)
    assert v.said_word == "sin"


@pytest.mark.parametrize("said", ["SUN", "  Sun ", "sun.", "Sun!", "'sun'"])
def test_speech_normalises_case_whitespace_punctuation(said):
    assert score_speech_response("sun", [], speech(said), CFG).correct is True


def test_speech_expected_word_is_also_normalised():
    assert score_speech_response("Sun", ["SUNNY."], speech("sunny"), CFG).correct is True


def test_speech_silence_is_unscorable_no_speech():
    silent = SpeechInput(words=[], speech_duration_ms=0, noise_flag=False)
    v = score_speech_response("sun", [], silent, CFG)
    assert v.status == ResponseStatus.UNSCORABLE
    assert v.unscorable_reason == UnscorableReason.NO_SPEECH
    assert v.correct is None


def test_speech_words_but_zero_duration_is_no_speech():
    v = score_speech_response("sun", [], speech("sun", duration_ms=0), CFG)
    assert v.unscorable_reason == UnscorableReason.NO_SPEECH


def test_speech_too_short():
    v = score_speech_response("sun", [], speech("sun", duration_ms=MIN_MS - 1), CFG)
    assert v.status == ResponseStatus.UNSCORABLE
    assert v.unscorable_reason == UnscorableReason.TOO_SHORT


def test_speech_exactly_min_duration_is_scored():
    v = score_speech_response("sun", [], speech("sun", duration_ms=MIN_MS), CFG)
    assert v.status == ResponseStatus.SCORED


def test_speech_confidence_just_below_threshold_is_unscorable():
    v = score_speech_response("sun", [], speech("sun", conf=MIN_CONF - 0.01), CFG)
    assert v.status == ResponseStatus.UNSCORABLE
    assert v.unscorable_reason == UnscorableReason.LOW_CONFIDENCE
    assert v.correct is None


def test_speech_confidence_exactly_at_threshold_is_scored():
    v = score_speech_response("sun", [], speech("sun", conf=MIN_CONF), CFG)
    assert v.status == ResponseStatus.SCORED


def test_speech_noise_flag_is_unscorable():
    v = score_speech_response("sun", [], speech("sun", noise=True), CFG)
    assert v.status == ResponseStatus.UNSCORABLE
    assert v.unscorable_reason == UnscorableReason.NOISY_AUDIO


def test_unscorable_wrong_looking_word_is_never_marked_incorrect():
    v = score_speech_response("sun", [], speech("zzz", conf=0.1), CFG)
    assert v.correct is None


def test_speech_thresholds_come_from_config_not_code():
    strict = {"asr": {**CFG["asr"], "min_audio_ms": 1500, "min_confidence": 0.95}}
    assert score_speech_response("sun", [], speech("sun"), strict).unscorable_reason == (
        UnscorableReason.TOO_SHORT
    )
    lenient = {"asr": {**CFG["asr"], "min_audio_ms": 10, "min_confidence": 0.1}}
    assert score_speech_response("sun", [], speech("sun", conf=0.2), lenient).status == (
        ResponseStatus.SCORED
    )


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


def test_speech_too_many_words_is_unscorable():
    limit = CFG["asr"]["max_transcript_words"]
    spoken = said(*[("cat", 0.9)] * limit, ("sun", 0.9))
    v = score_speech_response("sun", [], spoken, CFG)
    assert (v.correct, v.unscorable_reason) == (None, UnscorableReason.TOO_MANY_WORDS)


def test_speech_fillers_do_not_count_towards_the_word_limit():
    spoken = said(*[("um", 0.9)] * 5, ("sun", 0.9))
    assert score_speech_response("sun", [], spoken, CFG).correct is True


def test_speech_only_fillers_is_no_speech():
    v = score_speech_response("sun", [], said(("um", 0.9), ("uh", 0.9)), CFG)
    assert v.unscorable_reason == UnscorableReason.NO_SPEECH


def test_speech_filler_that_is_the_answer_is_still_judged():
    assert score_speech_response("ah", [], said(("ah", 0.9)), CFG).correct is True


def test_speech_unclear_filler_does_not_hide_a_clear_answer():
    v = score_speech_response("sun", [], said(("um", 0.05), ("sun", 0.9)), CFG)
    assert (v.correct, v.asr_confidence) == (True, pytest.approx(0.9))


def test_speech_clear_filler_does_not_rescue_an_unclear_answer():
    v = score_speech_response("sun", [], said(("um", 0.9), ("sun", 0.2)), CFG)
    assert v.unscorable_reason == UnscorableReason.LOW_CONFIDENCE


# --- retry -------------------------------------------------------------------------------------


def test_retry_after_first_unscorable():
    r = result(status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH)
    assert should_retry(r, CFG) is True


def test_no_retry_after_limit_reached():
    r = result(
        status=ResponseStatus.UNSCORABLE,
        reason=UnscorableReason.NO_SPEECH,
        attempt_no=MAX_RETRIES + 1,
    )
    assert should_retry(r, CFG) is False


@pytest.mark.parametrize("status", [ResponseStatus.SCORED, ResponseStatus.SKIPPED])
def test_no_retry_unless_unscorable(status):
    assert should_retry(result(status=status), CFG) is False


def test_retry_limit_is_read_from_config():
    def attempt(n):
        return result(
            status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NOISY_AUDIO, attempt_no=n
        )

    assert should_retry(attempt(1), {"stage1": {"max_retries_per_item": 0}}) is False
    two = {"stage1": {"max_retries_per_item": 2}}
    assert [should_retry(attempt(n), two) for n in (1, 2, 3)] == [True, True, False]


def test_retry_succeeds_earlier_attempt_kept_but_excluded_from_score():
    first = result(
        status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.LOW_CONFIDENCE, attempt_no=1
    )
    second = result(correct=True, attempt_no=2)
    s = summarize([first, second])
    assert (s.n_scorable, s.n_correct, s.n_unscorable, s.n_skipped) == (1, 1, 0, 0)
    assert s.score == 1.0


def test_two_unscorable_in_a_row_excluded_and_counted_once():
    a1 = result(status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH, attempt_no=1)
    a2 = result(status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH, attempt_no=2)
    s = summarize([a1, a2])
    assert (s.n_scorable, s.n_unscorable) == (0, 1)
    assert s.score is None


def test_attempt_order_in_input_does_not_matter():
    first = result(status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH)
    second = result(correct=False, attempt_no=2)
    assert summarize([second, first]).n_scorable == 1


@pytest.mark.parametrize("reverse", [False, True])
def test_later_stage_run_counts_whatever_the_input_order(reverse):
    rs = [result(stage_run_id=1, correct=True), result(stage_run_id=2, correct=False)]
    s = summarize(rs[::-1] if reverse else rs)
    assert (s.n_scorable, s.score) == (1, 0.0)


@pytest.mark.parametrize("reverse", [False, True])
def test_unscorable_repeat_does_not_replace_a_scored_answer(reverse):
    rs = [
        result(stage_run_id=1, correct=True),
        result(
            stage_run_id=2, status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH
        ),
    ]
    s = summarize(rs[::-1] if reverse else rs)
    assert (s.n_scorable, s.n_correct, s.n_unscorable) == (1, 1, 0)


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


def test_summarize_mixed_statuses():
    rs = [
        result(item_id=1, correct=True, response_time_ms=1000),
        result(item_id=2, correct=False, response_time_ms=3000),
        result(item_id=3, status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.NO_SPEECH),
        result(item_id=4, status=ResponseStatus.SKIPPED, response_time_ms=None),
        result(item_id=5, correct=True, response_time_ms=2000),
    ]
    s = summarize(rs)
    assert s.n_scorable == 3
    assert s.n_correct == 2
    assert s.n_unscorable == 1
    assert s.n_skipped == 1
    assert s.score == pytest.approx(2 / 3)
    assert s.mean_response_time_ms == pytest.approx(2000)


def test_summarize_zero_scorable_gives_none_not_zero():
    rs = [
        result(item_id=1, status=ResponseStatus.UNSCORABLE, reason=UnscorableReason.TOO_SHORT),
        result(item_id=2, status=ResponseStatus.SKIPPED),
    ]
    s = summarize(rs)
    assert s.n_scorable == 0
    assert s.score is None
    assert s.mean_response_time_ms is None


def test_summarize_empty():
    s = summarize([])
    assert (s.n_scorable, s.n_unscorable, s.n_skipped) == (0, 0, 0)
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
        result(item_id=4, task_code="1C", status=ResponseStatus.SKIPPED),
    ]
    by = summarize_by_task(rs)
    assert set(by) == {"1A", "1B", "1C"}
    assert by["1A"].score == pytest.approx(0.5)
    assert by["1B"].score == 1.0
    assert by["1C"].score is None
    assert by["1C"].n_skipped == 1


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


def test_retry_dedup_applies_within_groups():
    first = result(
        item_id=7,
        task_code="1A",
        status=ResponseStatus.UNSCORABLE,
        reason=UnscorableReason.NOISY_AUDIO,
    )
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


def test_item_result_correct_must_be_none_unless_scored():
    with pytest.raises(ValueError, match="correct"):
        ItemResult(
            item_id=1,
            stage_run_id=1,
            task_code="1D",
            stage_no=1,
            level=None,
            status=ResponseStatus.UNSCORABLE,
            correct=False,
            response_time_ms=None,
            attempt_no=1,
            unscorable_reason=UnscorableReason.NO_SPEECH,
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


def test_item_result_unscorable_requires_reason():
    with pytest.raises(ValueError, match="reason"):
        ItemResult(
            item_id=1,
            stage_run_id=1,
            task_code="1D",
            stage_no=1,
            level=None,
            status=ResponseStatus.UNSCORABLE,
            correct=None,
            response_time_ms=None,
            attempt_no=1,
        )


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


def test_row_for_unscorable_keeps_reason_and_no_verdict():
    v = score_speech_response("sun", [], speech("sun", noise=True), CFG)
    r = make_item_result(
        v, item_id=5, stage_run_id=1, task_code="1D", stage_no=1, level=None,
        response_time_ms=None, attempt_no=1
    )
    row = to_item_response_row(
        r, asr_provenance={"asr_model": "test-asr", "pipeline_version": "0.0"}
    )
    assert row["status"] == ResponseStatus.UNSCORABLE
    assert row["correct"] is None
    assert row["events_json"]["unscorable_reason"] == "noisy_audio"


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


def test_row_for_skipped_and_silent_needs_no_provenance():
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
    assert row["status"] == ResponseStatus.SKIPPED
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
    v = Verdict(status=ResponseStatus.SKIPPED)
    assert v.correct is None
