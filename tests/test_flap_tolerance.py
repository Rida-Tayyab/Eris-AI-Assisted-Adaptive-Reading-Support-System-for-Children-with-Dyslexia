"""tests/test_flap_tolerance.py - t<->d is tolerated ONLY as an intervocalic flap, and only
when assessment_config.json enables it (default: off).

Before the fix, CONSONANT_LENITIONS excused t<->d "independent of word", so a genuine
voicing substitution such as "cat" read as "cad" was never flagged.
"""
import json

import pytest

from eris import classifier as pc
from eris.assessment_config import (
    DEFAULT_CONFIG_PATH,
    flap_tolerance_enabled,
    load_assessment_config,
)

# (label, word, expected, predicted, expected_prob, predicted_prob, is_word_final,
#  next_expected, prev_expected)
FLAP_CONTEXTS = [
    ("water: medial t between vowels", "water", "t", "d", 0.03, 0.40, False, "ɚ", "ɔ"),
    ("cat is: final t before vowel-initial word", "cat", "t", "d", 0.03, 0.40, True, "ɪ", "æ"),
    ("ladder: medial d between vowels", "ladder", "d", "t", 0.03, 0.40, False, "ɚ", "æ"),
    ("party: t after r, before vowel", "party", "t", "d", 0.03, 0.40, False, "i", "r"),
    ("party with raw vocab token ɹ", "party", "t", "d", 0.03, 0.40, False, "i", "ɹ"),
]
NON_FLAP_CONTEXTS = [
    ("cat.: final t at end of utterance", "cat", "t", "d", 0.03, 0.40, True, "", "æ"),
    ("cat. CONFIDENT: rule-(b) path", "cat", "t", "d", 0.02, 0.85, True, "", "æ"),
    ("cat sat: final t before consonant", "cat", "t", "d", 0.03, 0.40, True, "s", "æ"),
    ("top: word-initial t", "top", "t", "d", 0.03, 0.40, False, "ɑ", ""),
    ("stop: t after a consonant", "stop", "t", "d", 0.03, 0.40, False, "ɑ", "s"),
    ("bad.: final d at end of utterance", "bad", "d", "t", 0.03, 0.40, True, "", "æ"),
    ("bad. CONFIDENT: rule-(b) path", "bad", "d", "t", 0.02, 0.85, True, "", "æ"),
]


def _classify(case, **kwargs):
    _, word, exp, pred, ep, pp, final, nxt, prev = case
    return pc.classify_phone(word, 0, exp, pred, ep, pp, 0.0, 0.1, is_word_final=final,
                             next_expected=nxt, prev_expected=prev, **kwargs)


def _ids(cases):
    return [c[0] for c in cases]


# --- flag ON: tolerate only in flap context ---------------------------------------------

@pytest.mark.parametrize("case", FLAP_CONTEXTS, ids=_ids(FLAP_CONTEXTS))
def test_flap_context_tolerated_when_enabled(case):
    ev = _classify(case, enable_flap_tolerance=True)
    assert (ev.category, ev.reason) == ("expected_reduction", "intervocalic_flap")


@pytest.mark.parametrize("case", NON_FLAP_CONTEXTS, ids=_ids(NON_FLAP_CONTEXTS))
def test_non_flap_context_flagged_even_when_enabled(case):
    """Includes the CONFIDENT cases: rule (b)'s low-confidence fallback must not excuse
    t<->d outside flap context either, or the bug would just move there."""
    ev = _classify(case, enable_flap_tolerance=True)
    assert ev.category == "error_candidate", (ev.category, ev.reason)


def test_no_context_supplied_is_not_a_flap():
    ev = pc.classify_phone("cat", 0, "t", "d", 0.03, 0.40, 0.0, 0.1, enable_flap_tolerance=True)
    assert ev.category == "error_candidate"


# --- flag OFF (the default): never tolerate t<->d ------------------------------------------

@pytest.mark.parametrize("case", FLAP_CONTEXTS + NON_FLAP_CONTEXTS,
                         ids=_ids(FLAP_CONTEXTS + NON_FLAP_CONTEXTS))
def test_t_d_always_flagged_when_disabled(case):
    ev = _classify(case, enable_flap_tolerance=False)
    assert ev.category == "error_candidate", (ev.category, ev.reason)


def test_classifier_default_is_disabled():
    ev = _classify(FLAP_CONTEXTS[0])  # "water", no flag passed
    assert ev.category == "error_candidate"


def test_classify_recording_passes_the_flag_through():
    _, word, exp, pred, ep, pp, final, nxt, prev = FLAP_CONTEXTS[0]
    row = {"word": word, "word_index": 0, "expected": exp, "predicted": pred,
           "expected_probability": ep, "predicted_probability": pp, "start": 0.0, "end": 0.1,
           "is_word_final": final, "next_expected": nxt, "prev_expected": prev}
    off = pc.classify_recording([row])
    on = pc.classify_recording([row], enable_flap_tolerance=True)
    assert off["phone_events"][0]["category"] == "error_candidate"
    assert on["phone_events"][0]["category"] == "expected_reduction"


# --- config: assessment_config.json is the source of truth ------------------------------

def test_project_config_default_is_off_and_marked_provisional():
    """Team decision: OFF by default (target readers are not expected to flap)."""
    config = load_assessment_config(DEFAULT_CONFIG_PATH)
    assert config["error_signals"]["enable_flap_tolerance"] is False
    assert "error_signals.enable_flap_tolerance" in config["provisional"]
    assert flap_tolerance_enabled(config) is False


def test_config_path_override_is_honoured(tmp_path, monkeypatch):
    config = load_assessment_config(DEFAULT_CONFIG_PATH)
    config["error_signals"]["enable_flap_tolerance"] = True
    path = tmp_path / "assessment_config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("ASSESSMENT_CONFIG_PATH", str(path))
    assert flap_tolerance_enabled() is True


def test_missing_flag_raises_instead_of_defaulting():
    with pytest.raises(KeyError):
        flap_tolerance_enabled({"error_signals": {}})


def test_non_boolean_flag_raises():
    with pytest.raises(TypeError):
        flap_tolerance_enabled({"error_signals": {"enable_flap_tolerance": "false"}})
