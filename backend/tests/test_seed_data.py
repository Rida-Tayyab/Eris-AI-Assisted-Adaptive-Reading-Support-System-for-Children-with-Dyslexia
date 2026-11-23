"""Tests for the seed content bank (D1-4). No database needed.

Counts and rules come from assessment_config.json, so changing the design there changes what
these tests expect. The second half checks the validator itself by breaking the data on purpose.
"""
import copy
from collections import Counter

import pytest

from app.config import load_config
from app.seed.validate import (
    HOMOPHONES,
    MIN_PASSAGES_PER_LEVEL,
    count_words,
    level_tasks,
    load_seed_data,
    nonword_task,
    validate_seed,
)


@pytest.fixture(scope="module")
def config():
    return load_config()


@pytest.fixture(scope="module")
def real_words():
    try:
        from english_words import get_english_words_set
    except ImportError:
        pytest.fail("english-words is missing. Run: pip install -r backend/requirements-dev.txt")
    return get_english_words_set(["gcide"], lower=True, alpha=True)


@pytest.fixture(scope="module")
def seed():
    return load_seed_data()


@pytest.fixture
def items(seed):
    return copy.deepcopy(seed[0])


@pytest.fixture
def passages(seed):
    return copy.deepcopy(seed[1])


# --- The real content ------------------------------------------------------------------------


def test_seed_content_is_valid(items, passages, config, real_words):
    assert validate_seed(items, passages, config, real_words=real_words) == []


def test_stage1_counts_per_task_match_the_config(items, config):
    core = Counter(i["task_code"] for i in items if i["pool"] == "core")
    assert {t: core[t] for t in config["stage1"]["task_order"]} == config["stage1"]["item_counts"]
    reserve = sum(1 for i in items if i["pool"] == "reserve")
    assert reserve >= config["stage1"]["extra_items_on_borderline"]
    assert sum(1 for i in items if i["pool"] == "practice") == 1
    assert sum(1 for i in items if i["pool"] == "mic_check") == 1


def test_stage2_counts_per_level_match_the_config(items, config):
    s2 = config["stage2"]
    for level, task in level_tasks(config).items():
        pool = Counter(i["pool"] for i in items if i["task_code"] == task and i["level"] == level)
        assert pool["ladder"] == s2["words_per_level"], f"level {level}"
        assert pool["spare"] >= s2["spare_words_per_level"], f"level {level}"
    nonwords = Counter(i["pool"] for i in items if i["task_code"] == nonword_task(config))
    assert nonwords["nonword"] == s2["nonword_items"]
    assert nonwords["spare"] >= s2["spare_nonword_items"]


def test_items_carry_stage_task_level_and_active_flag(items):
    for item in items:
        assert item["stage_no"] in (1, 2)
        assert item["task_code"].startswith(("MIC", str(item["stage_no"])))
        assert isinstance(item["active"], bool)
        assert item["prompt_json"] and item["expected_json"]
        if item["stage_no"] == 2 and item["task_code"] != "2E":
            assert item["level"] in (1, 2, 3, 4)
        else:
            assert item["level"] is None


def test_there_are_at_least_three_passages_per_level(passages, config):
    per_level = Counter(p["level"] for p in passages)
    for level in config["stage2"]["levels"]:
        assert per_level[level] >= MIN_PASSAGES_PER_LEVEL


def test_passage_word_counts_are_filled_in_correctly(passages):
    for passage in passages:
        assert passage["word_count"] == count_words(passage["text"]), passage["seed_key"]


def test_every_passage_has_one_question_of_each_kind(passages, config):
    slots = [set(t.split("_or_")) for t in config["stage5"]["question_types"]]
    for passage in passages:
        questions = passage["questions"]
        assert len(questions) == config["stage5"]["questions"], passage["seed_key"]
        for slot in slots:
            assert sum(1 for q in questions if q["type"] in slot) == 1, passage["seed_key"]


def test_every_question_has_exactly_one_correct_option(passages):
    for passage in passages:
        for q in passage["questions"]:
            ids = [o["id"] for o in q["options"]]
            assert len(ids) >= 2 and len(set(ids)) == len(ids), q["seed_key"]
            assert ids.count(q["correct_option"]) == 1, q["seed_key"]
            assert len({o["text"] for o in q["options"]}) == len(ids), q["seed_key"]


def test_correct_options_are_not_always_in_the_same_position(passages):
    positions = Counter(q["correct_option"] for p in passages for q in p["questions"])
    assert len(positions) >= 3


def test_nonwords_are_not_real_words(items, passages, config, real_words):
    task = nonword_task(config)
    nonwords = [i["prompt_json"]["nonword"] for i in items if i["task_code"] == task]
    assert len(nonwords) >= config["stage2"]["nonword_items"]
    story_words = {w.lower() for p in passages for w in p["text"].replace(".", " ").split()}
    for word in nonwords:
        assert word not in real_words, f"{word!r} is in the English word list"
        assert word not in story_words


def test_speech_scored_words_avoid_homophones(items):
    words = [i["prompt_json"]["word"].lower() for i in items if "word" in i["prompt_json"]]
    assert words, "no word items found"
    assert not set(words) & HOMOPHONES


def test_letter_identification_items_hold_confusion_pairs(items, config):
    groups = [set(g) for g in config["error_signals"]["reversal_groups"]]
    for item in (i for i in items if i["task_code"] == "1E"):
        pairs = item["expected_json"]["confusion_pairs"]
        assert pairs
        for pair in pairs:
            assert item["expected_json"]["answer"] in pair
            assert any(set(pair) <= g for g in groups)


def test_audio_prompts_are_kept_in_prompt_json(items):
    for item in items:
        if item["task_code"] in ("1A", "1E"):
            assert item["prompt_json"].get("tts_text") or item["prompt_json"].get("audio_file")


def test_no_diagnostic_wording_in_any_text(items, passages):
    from app.seed.validate import DIAGNOSTIC_WORDS, _strings

    for row in [*items, *passages]:
        for text in _strings(row):
            assert not DIAGNOSTIC_WORDS.search(text), (row["seed_key"], text)


# --- The validator itself: break the data on purpose and expect a complaint ------------------


def _drop_core_1a(items, passages):
    items.remove(next(i for i in items if i["task_code"] == "1A" and i["pool"] == "core"))


def _switch_off_a_core_item(items, passages):
    next(i for i in items if i["seed_key"] == "1D_01")["active"] = False


def _duplicate_key(items, passages):
    items[1]["seed_key"] = items[0]["seed_key"]


def _duplicate_content(items, passages):
    clone = copy.deepcopy(next(i for i in items if i["seed_key"] == "1D_02"))
    clone["seed_key"] = "1D_99"
    clone["pool"] = "reserve"
    items.append(clone)


def _repeat_option_id(items, passages):
    options = passages[0]["questions"][0]["options"]
    options[1]["id"] = options[0]["id"]


def _bad_correct_option(items, passages):
    passages[0]["questions"][0]["correct_option"] = "z"


def _wrong_word_count(items, passages):
    passages[0]["word_count"] += 1


def _drop_a_level_2_passage(items, passages):
    passages[:] = [p for p in passages if p["seed_key"] != "P2C"]


def _homophone_word(items, passages):
    next(i for i in items if i["seed_key"] == "1D_02")["prompt_json"]["word"] = "witch"


def _diagnostic_wording(items, passages):
    passages[0]["questions"][0]["question"] = "Does this show dyslexia?"


def _missing_confusion_pairs(items, passages):
    del next(i for i in items if i["seed_key"] == "1E_01")["expected_json"]["confusion_pairs"]


def _missing_audio(items, passages):
    del next(i for i in items if i["seed_key"] == "1A_01")["prompt_json"]["tts_text"]


def _two_questions_of_one_kind(items, passages):
    passages[0]["questions"][0]["type"] = "inference"


def _nonword_is_a_real_word(items, passages):
    next(i for i in items if i["seed_key"] == "2E_01")["prompt_json"]["nonword"] = "zip"


def _passages_get_shorter(items, passages):
    for p in passages:
        if p["level"] == 4:
            p["text"] = "Bees work."
            p["word_count"] = 2


BREAKERS = [
    (_drop_core_1a, "core items"),
    (_switch_off_a_core_item, "core items"),
    (_duplicate_key, "duplicate item seed_key"),
    (_duplicate_content, "duplicates"),
    (_repeat_option_id, "duplicate option ids"),
    (_bad_correct_option, "must match exactly one option"),
    (_wrong_word_count, "word_count"),
    (_drop_a_level_2_passage, "Level 2: 2 passages"),
    (_homophone_word, "homophone"),
    (_diagnostic_wording, "diagnostic wording"),
    (_missing_confusion_pairs, "confusion_pairs"),
    (_missing_audio, "needs tts_text"),
    (_two_questions_of_one_kind, "needs exactly 1 question"),
    (_nonword_is_a_real_word, "is a real word"),
    (_passages_get_shorter, "average passage length falls"),
]


@pytest.mark.parametrize(("breaker", "expected"), BREAKERS, ids=[b.__name__ for b, _ in BREAKERS])
def test_validator_catches_broken_content(breaker, expected, items, passages, config, real_words):
    breaker(items, passages)
    problems = validate_seed(items, passages, config, real_words=real_words)
    assert any(expected in problem for problem in problems), problems
