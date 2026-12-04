"""ASM-5: self-corrections are counted (they were always 0).

The words go through the real alignment (eris.pipeline.word_events_from_alignment), so the
extra words carry the pipeline's own "kind" key; the old sight-word scorer read "type", which
is never set. eris_assessment itself loads the speech models (torch), which CI does not install,
so its scorer is checked by reading the source; the counting lives in the light eris.pipeline.
"""
from pathlib import Path

import pytest
from eris.assessment_config import guessing_min_distinct_wrong_words, load_assessment_config
from eris.pipeline import DEFAULT_CFG, count_self_corrections, word_events_from_alignment

CFG = load_assessment_config()
GUESS_MIN = guessing_min_distinct_wrong_words(CFG)


def heard(*words: str) -> list[dict]:
    return [{"word": w, "start": 0.1 * k, "end": 0.1 * k + 0.05} for k, w in enumerate(words)]


def corrections(reference: str, *spoken: str, min_wrong: int = GUESS_MIN) -> int:
    events, extra = word_events_from_alignment(reference.split(), heard(*spoken), DEFAULT_CFG)
    return count_self_corrections(events, extra, min_wrong)


# --- acceptance criteria ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [(("bog", "dog"), 1), (("dog",), 0), (("dog", "dog"), 0)],
    ids=["bog_dog", "dog", "dog_dog"],
)
def test_acceptance_criteria(spoken, expected):
    assert corrections("dog", *spoken) == expected


def test_the_pipeline_marks_extra_words_with_kind_not_type():
    _, extra = word_events_from_alignment(["dog"], heard("dog", "dog"), DEFAULT_CFG)
    assert [x["kind"] for x in extra] == ["repetition"]
    assert all("type" not in x for x in extra)


# --- the same rules as the assessment scorer (ASM-2) -----------------------------------------


@pytest.mark.parametrize(
    "spoken",
    [
        ("d", "o", "g", "dog"),  # sounding out is not a wrong attempt
        ("do", "dog"),  # a piece of the word
        ("dog", "bog"),  # the right word, then a wrong one: no correction
        ("bog",),  # wrong and never corrected
        (),  # nothing heard
    ],
)
def test_these_are_not_self_corrections(spoken):
    assert corrections("dog", *spoken) == 0


@pytest.mark.xfail(
    strict=True,
    reason="known limitation (see count_self_corrections): a wrong word inside the target is "
    "taken for a piece of it; a fix must change the scorer's guessing rule too",
)
@pytest.mark.parametrize("wrong", ["her", "here"])
def test_a_wrong_word_inside_the_target_is_a_self_correction(wrong):
    assert corrections("there", wrong, "there") == 1


def test_the_same_wrong_word_twice_then_the_right_one_is_one_correction():
    assert corrections("dog", "bog", "bog", "dog") == 1


def test_several_different_wrong_words_is_guessing_not_a_self_correction():
    # guessing.min_distinct_wrong_words (2): "bog ... log ... dog" is whole-word guessing.
    assert GUESS_MIN == 2
    assert corrections("dog", "bog", "log", "dog") == 0


def test_the_guessing_threshold_comes_from_config():
    assert corrections("dog", "bog", "log", "dog", min_wrong=3) == 1


def test_a_bad_threshold_in_config_is_rejected():
    for bad in (0, "2", True, None):
        with pytest.raises(TypeError):
            guessing_min_distinct_wrong_words({"guessing": {"min_distinct_wrong_words": bad}})


# --- passages (Stage 3, ASM-7 reuses the helper) ------------------------------------------------


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        (("the", "bog", "dog", "ran"), 1),  # corrected the second word
        (("bat", "the", "dog", "bun", "ran"), 2),  # corrected the first and the third
        (("the", "the", "dog", "ran"), 0),  # repeated the previous word
        (("the", "dog", "dog", "ran"), 0),  # repeated the word itself
        (("the", "dog", "ran"), 0),
        (("the", "bog", "ran"), 0),  # a substitution, never corrected
    ],
)
def test_passage_self_corrections(spoken, expected):
    assert corrections("the dog ran", *spoken) == expected


# --- the sight-word scorer uses the helper ---------------------------------------------------


def test_the_sight_word_scorer_counts_with_the_shared_helper():
    source = (Path(__file__).resolve().parents[2] / "eris_assessment" / "scorers.py").read_text(
        encoding="utf-8"
    )
    sight_word = source.split("def score_sight_word", 1)[1].split("\ndef ", 1)[0]
    assert "count_self_corrections(" in sight_word
    assert 'get("type")' not in sight_word
