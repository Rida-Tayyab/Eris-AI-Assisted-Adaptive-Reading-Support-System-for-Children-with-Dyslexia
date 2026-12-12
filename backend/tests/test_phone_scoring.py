"""ASM-14 review: 1B and 1C are judged by the phone model, so their scorers must be able to say
"wrong", and every 1C item must be one the scorer can judge.

eris_assessment loads the speech models (torch) at import, which CI does not install, so the
scorers are checked by reading their source (as test_self_correction does). The rule they use
lives in the light eris.classifier and is run here on events from the real classify_phone.
"""
from dataclasses import asdict
from pathlib import Path

import pytest
from eris.classifier import classify_phone, phones_all_said
from eris.letter_sounds import LETTER_SOUNDS

from app.config import get_config
from app.seed.validate import load_seed_data, validate_seed

REPO = Path(__file__).resolve().parents[2]
CAT = ["k", "æ", "t"]


def said(*heard: tuple[str, float]) -> list[dict]:
    """Phone events for "cat" as the phone branch reports them: what the model heard for each
    expected sound, and how sure it was of the expected one."""
    return [
        asdict(classify_phone("cat", 0, expected, phone, expected_prob, 0.9,
                              start=0.1 * i, end=0.1 * i + 0.08))
        for i,(expected, (phone, expected_prob)) in enumerate(zip(CAT, heard, strict=True))
    ]


# --- 1B: saying a word's sounds -----------------------------------------------------------------


def test_the_words_own_sounds_are_right():
    events = said(("k", 0.9), ("æ", 0.9), ("t", 0.9))
    assert [e["category"] for e in events] == ["match"] * 3
    assert phones_all_said(events) is True


@pytest.mark.parametrize(
    ("case", "heard"),
    [
        ("another word (dog)", [("d", 0.02), ("ɒ", 0.02), ("g", 0.02)]),
        ("one wrong sound (cap)", [("k", 0.9), ("æ", 0.9), ("p", 0.02)]),
    ],
)
def test_other_sounds_are_wrong(case, heard):
    events = said(*heard)
    assert "error_candidate" in {e["category"] for e in events}, case
    assert phones_all_said(events) is False, case


def test_nothing_aligned_is_not_right():
    assert phones_all_said([]) is False


def _function(path: str, name: str) -> str:
    source = (REPO / path).read_text(encoding="utf-8")
    return source.split(f"def {name}", 1)[1].split("\ndef ", 1)[0]


def test_the_segmenting_scorer_uses_the_rule():
    """The old rule counted sounds not marked insufficient_evidence, a category classify_phone
    never gives, so every answer was right."""
    scorer = _function("eris_assessment/scorers.py", "score_segmenting")
    assert "correct = phones_all_said(events)" in scorer
    assert "insufficient_evidence" not in scorer


# --- 1C: the sound of the letters shown ---------------------------------------------------------


def test_the_letter_sound_scorer_reads_the_shared_table():
    source = (REPO / "eris_assessment" / "scorers.py").read_text(encoding="utf-8")
    assert "from eris.letter_sounds import LETTER_SOUNDS" in source
    assert "LETTER_SOUNDS = {" not in source  # one table, not two that can drift apart


def test_every_1c_item_has_a_sound_the_scorer_knows():
    items, _ = load_seed_data()
    letters = [i["prompt_json"]["grapheme"] for i in items if i["task_code"] == "1C"]
    assert letters
    assert [g for g in letters if g.lower() not in LETTER_SOUNDS] == []


def test_a_1c_item_the_scorer_cannot_judge_is_refused():
    """The scorer raises for letters it has no sound for, so the child would be stuck on a
    listen that fails every time: such an item never gets into the content bank."""
    items, passages = load_seed_data()
    item = next(i for i in items if i["task_code"] == "1C")
    assert "igh" not in LETTER_SOUNDS
    item["prompt_json"]["grapheme"] = item["expected_json"]["answer"] = "igh"
    item["expected_json"]["accepted_variants"] = ["igh"]
    problems = validate_seed(items, passages, get_config())
    assert any("no sound for 'igh'" in p for p in problems), problems
