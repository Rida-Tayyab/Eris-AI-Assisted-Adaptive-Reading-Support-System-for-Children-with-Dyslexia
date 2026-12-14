"""ASM-14 review: 1B and 1C are judged by the phone model, so their scorers must be able to say
"wrong", and every 1C item must be one the scorer can judge.

eris_assessment loads the speech models (torch) at import, which CI does not install, so the
scorers are checked by reading their source (as test_self_correction does). The rule they use
lives in the light eris.classifier and is run here on events from the real classify_phone.
"""
from dataclasses import asdict
from pathlib import Path

import pytest
from eris.assessment_config import letter_sound_rule
from eris.classifier import classify_phone, heard_phones, phones_all_said, raw_reference_phones
from eris.letter_sounds import LETTER_SOUNDS, heard_the_sound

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


# --- 1C: compared with the letter's sound, not eSpeak's reading of it ----------------------------

# The phone model's symbols (Pasketti's vocab, after canon_single), as the live worker loaded them.
# The model itself is not installed in CI; if it changes, re-read its vocab and update this.
MODEL_PHONES = set("bcdefghijklmnoprstuvwxz") | set("æçðŋɐɑɔəɚɛɟɪɫɬɾʁʃʊʌʒʔʝʤʧθχ")


@pytest.mark.parametrize(("raw", "phones"), [
    ("m", ["m"]),             # eSpeak read it as the letter name /ɛm/
    ("t", ["t"]),             # eSpeak: /ti/
    ("ʃ", ["ʃ"]),             # eSpeak: nothing at all, so the scorer raised
    ("ʧ", ["ʧ"]),
    ("dʒ", ["ʤ"]),            # one affricate, as the eSpeak path merges it
    ("ʃən", ["ʃ", "ə", "n"]),
])
def test_a_raw_sound_is_its_own_phones(raw, phones):
    assert raw_reference_phones(raw) == phones


def test_every_letter_sound_is_made_of_phones_the_model_has():
    """A phone the model lacks is dropped before alignment; with nothing left, the scorer raises
    and the child is stuck. "o" was /ɒ/, which the model does not have."""
    lacking = {g: raw for g, raw in LETTER_SOUNDS.items()
               if not raw_reference_phones(raw)
               or not set(raw_reference_phones(raw)) <= MODEL_PHONES}
    assert lacking == {}


def test_the_phone_branch_uses_the_raw_sound_when_asked():
    """reference_is_raw_phones was documented and passed by the 1C scorer, but never read: every
    letter went through eSpeak."""
    branch = _function("eris/phone_branch.py", "run_pasketti_eris")
    assert "if reference_is_raw_phones:" in branch
    assert "pc.raw_reference_phones(w)" in branch
    assert "reference_is_raw_phones=True" in _function("eris_assessment/scorers.py",
                                                       "score_letter_sound")


# --- 1C: the sound, with a vowel around it at most -----------------------------------------------
# What the real phone model heard (greedy decoding) for each answer, from a Windows text-to-speech
# voice and the recorded clips: the alignment alone scored every one of these correct.


def sound_heard(heard: str, letter: str) -> bool:
    vowels, max_before, max_after = letter_sound_rule(get_config())
    return heard_the_sound(heard.split(), raw_reference_phones(LETTER_SOUNDS[letter]),
                           vowels, max_before, max_after)


@pytest.mark.parametrize(("heard", "letter"), [
    ("m u n", "m"),    # "moon": a word
    ("m æ t", "m"),    # "mat"
    ("t ʌ k", "t"),    # "top"
    ("ʧ", "sh"),       # "ch" for sh: a different sound
    ("z", "s"),        # "zzz" for s
    ("ʃ e ɪ", "sh"),   # two vowels after it
    ("ə ɪ m", "m"),    # two vowels before it
    ("", "m"),         # nothing heard
])
def test_a_word_or_a_different_sound_is_wrong(heard, letter):
    assert sound_heard(heard, letter) is False


@pytest.mark.parametrize(("heard", "letter"), [
    ("m", "m"),
    ("ʃ", "sh"),
    ("t ɪ", "t"),      # the recorded t clip
    ("t ə", "t"),      # "tuh"
    ("m ʌ", "m"),      # "muh"
    ("ɪ m", "m"),      # "em": the letter name keeps the sound
    ("ɛ s", "s"),      # "ess"
    ("t i", "t"),      # "tee"
    ("s i", "s"),      # "see"
    ("ə m ə", "m"),    # a vowel on both sides
    ("m m", "m"),      # the sound said twice
    ("ɪ", "i"),        # the recorded i clip
])
def test_the_sound_with_a_vowel_around_it_is_right(heard, letter):
    assert sound_heard(heard, letter) is True


def test_the_settings_come_from_the_config():
    config = get_config()
    rule = config["letter_sound"]
    assert letter_sound_rule(config) == (frozenset(rule["vowels_around_sound"]),
                                         rule["max_vowels_before_sound"],
                                         rule["max_vowels_after_sound"])
    assert {"letter_sound.vowels_around_sound", "letter_sound.max_vowels_before_sound",
            "letter_sound.max_vowels_after_sound"} <= set(config["provisional"])
    # Only vowels: another consonant around the sound is a word, never accepted.
    assert set(rule["vowels_around_sound"]) <= set("iɪeɛæaɑɒɔoʊuʌəɜɐɚɝ")


@pytest.mark.parametrize("bad", [
    {"vowels_around_sound": "ə", "max_vowels_before_sound": 1, "max_vowels_after_sound": 1},
    {"vowels_around_sound": ["ə"], "max_vowels_before_sound": -1, "max_vowels_after_sound": 1},
    {"vowels_around_sound": ["ə"], "max_vowels_before_sound": 1, "max_vowels_after_sound": True},
])
def test_a_wrong_setting_is_refused(bad):
    with pytest.raises(TypeError):
        letter_sound_rule({"letter_sound": bad})


def test_heard_phones_is_the_greedy_decoding():
    tokens = {0: "<blank>", 1: "ɪ", 2: "m", 3: "|", 4: "ː"}
    frames = [0, 1, 1, 0, 2, 2, 3, 4, 0, 2]   # repeats and blanks collapse; | and ː are not phones
    assert heard_phones(frames, tokens, blank_id=0) == ["ɪ", "m", "m"]


def test_the_1c_scorer_refuses_other_sounds():
    """The alignment scores only the expected phone; the scorer also checks all that was heard."""
    assert "'heard_phones': heard" in (REPO / "eris/phone_branch.py").read_text(encoding="utf-8")
    scorer = _function("eris_assessment/scorers.py", "score_letter_sound")
    assert 'report["heard_phones"]' in scorer
    assert "heard_the_sound(" in scorer
    assert "and sound_heard" in scorer
