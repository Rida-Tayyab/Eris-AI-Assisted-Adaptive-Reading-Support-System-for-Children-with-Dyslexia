"""tests/test_pipeline_profile.py - ReadingSession's error_profile counts only the six error types.

word_substitution and insertion are raw pipeline labels (eris/error_types.NON_ERROR_TYPES),
not error types, so they must not appear in the error profile - the same rule the
intervention layer applies. Drives the real ReadingSession with a fake pipeline that
returns canned segment results, so no ASR/phone models are loaded.

fuse() never leaves a substituted word with only word_substitution: with no phone-level
candidate for the word, it also emits a word-level-only phonological_substitution, so the
mistake still reaches the error profile.
"""
from eris.error_types import NON_ERROR_TYPES
from eris.pipeline import DEFAULT_CFG, ReadingSession, fuse, word_events_from_alignment
from eris_intervention.types import DEFAULT_ERROR_TYPES


class _FakePipeline:
    def __init__(self, results):
        self._results = iter(results)

    def run(self, audio_16k, reference_text, segment_id):
        return next(self._results)


def _result(candidate_errors, word_events=()):
    return {
        "segment_id": "seg", "status": "final", "timing": {"total_s": 0.1},
        "word_events": list(word_events), "phone_branch": None,
        "candidate_errors": candidate_errors,
    }


def _run(*results):
    session = ReadingSession(_FakePipeline(results))
    for i in range(len(results)):
        session.process_segment(f"seg_{i}", None, "reference text")
    return session.profile


def _phone(kind, expected, observed, word="tug"):
    return {"type": kind, "word": word, "expected": expected, "observed": observed,
            "reliability": "medium"}


def test_near_miss_substitution_is_not_double_counted():
    """Regression: a near-miss substituted word emits BOTH word_substitution and
    phonological_substitution for the same word (eris/pipeline.py fuse()). That is one
    mistake, so the error profile must go up by 1, not 2."""
    profile = _run(_result(
        candidate_errors=[
            {"type": "word_substitution", "word": "tug", "heard": "tag",
             "reliability": "medium"},
            _phone("phonological_substitution", "ʌ", "æ"),
        ],
        word_events=[{"word": "tug", "word_index": 0, "status": "substituted",
                      "near_miss": True}],
    ))

    assert dict(profile["error_profile"]) == {"phonological_substitution": 1}
    # The substituted word itself is still recorded - just outside the error profile.
    assert profile["word_status"]["substituted"] == 1
    assert profile["word_errors"]["tug"] == 1
    # Phone-pair evidence for the phonological error is unaffected.
    assert dict(profile["phone_pairs"]) == {("ʌ", "æ"): 1}


def test_insertion_is_not_counted():
    profile = _run(_result([
        {"type": "insertion", "heard": "right", "reliability": "medium"},
        {"type": "repetition", "heard": "pulled", "reliability": "medium"},
    ]))
    assert dict(profile["error_profile"]) == {"repetition": 1}


def test_substitution_without_phone_evidence_is_counted_once():
    """A substitution with no phone-level evidence used to emit only word_substitution, so
    it vanished from the error profile. fuse() now pairs it with a word-level-only
    phonological_substitution (no expected/observed phones), which counts it exactly once
    and adds nothing to phone_pairs."""
    profile = _run(_result(
        candidate_errors=[
            {"type": "word_substitution", "word": "quick", "heard": "quiet",
             "reliability": "medium"},
            {"type": "phonological_substitution", "word": "quick", "heard": "quiet",
             "evidence": ["asr"], "reliability": "low"},
        ],
        word_events=[{"word": "quick", "word_index": 0, "status": "substituted",
                      "near_miss": False}],
    ))
    assert dict(profile["error_profile"]) == {"phonological_substitution": 1}
    assert profile["word_status"]["substituted"] == 1
    assert dict(profile["phone_pairs"]) == {}


# --- fuse(): every substituted word leaves a counted error type -----------------------------

_REF = ["we", "jump", "high"]


def _phone_report():
    """Pasketti evidence for "jump" (word_index 1): /ʌ/ heard as /æ/."""
    phones = [("dʒ", "match"), ("ʌ", "substitution"), ("m", "match"), ("p", "match")]
    return {
        "phone_events": [{"word": "jump", "word_index": 1, "expected_phone": p, "category": c,
                          "start": 0.5, "end": 0.9} for p, c in phones],
        "candidate_errors": [{"word": "jump", "word_index": 1, "expected": "ʌ", "observed": "æ",
                              "expected_confidence": 0.3, "observed_confidence": 0.7,
                              "start": 0.5, "end": 0.9}],
    }


def _fuse(heard, phone_report=None):
    hyp = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4, "confidence": 0.9}
           for i, w in enumerate(heard.split())]
    events, extra = word_events_from_alignment(_REF, hyp, DEFAULT_CFG)
    return fuse(_REF, events, extra, phone_report, DEFAULT_CFG)


def _for_word(cands, word_index=1):
    return [c for c in cands if c.get("word_index") == word_index]


def _counted(cands):
    return [c for c in cands if c["type"] not in NON_ERROR_TYPES]


def _assert_word_level_only(c):
    assert c["type"] == "phonological_substitution"
    assert c["evidence"] == ["asr"]
    assert c["reliability"] == "low"
    assert c["review_required"] is True
    assert "no phone-level evidence" in c["note"]
    assert "expected" not in c and "observed" not in c


def test_fuse_far_substitution_without_phone_report_emits_word_level_error():
    cands, _ = _fuse("we dog high")
    word = _for_word(cands)
    assert [c["type"] for c in word] == ["word_substitution", "phonological_substitution"]
    assert len(_counted(word)) == 1
    _assert_word_level_only(_counted(word)[0])


def test_fuse_far_substitution_with_suppressed_phone_evidence_emits_word_level_error():
    """Phone candidates for a far substitution are suppressed, so none reach candidate_errors -
    the word-level-only error stands in for them."""
    cands, suppressed = _fuse("we dog high", _phone_report())
    assert [s["suppressed_reason"] for s in suppressed] == [
        "different_word_heard_phone_alignment_unreliable"]
    counted = _counted(_for_word(cands))
    assert len(counted) == 1
    _assert_word_level_only(counted[0])


def test_fuse_near_miss_without_phone_report_emits_word_level_error():
    cands, _ = _fuse("we jumps high")
    counted = _counted(_for_word(cands))
    assert len(counted) == 1
    _assert_word_level_only(counted[0])


def test_fuse_near_miss_with_phone_evidence_is_unchanged():
    """Phone-level candidates present: only the phone-confirmed error is counted, and no
    word-level-only one is added (no double count)."""
    cands, suppressed = _fuse("we jamp high", _phone_report())
    word = _for_word(cands)
    assert [c["type"] for c in word] == ["word_substitution", "phonological_substitution"]
    counted = _counted(word)
    assert len(counted) == 1
    assert counted[0]["evidence"] == ["pasketti", "asr"]
    assert counted[0]["reliability"] == "medium"
    assert (counted[0]["expected"], counted[0]["observed"]) == ("ʌ", "æ")
    assert suppressed == []


def test_fuse_correct_words_get_no_word_level_error():
    cands, _ = _fuse("we jump high")
    assert cands == []


def test_six_error_types_still_counted_and_match_intervention_taxonomy():
    """Every one of the six types is still counted (phonological_omission folds into
    phonological_substitution), and the profile's keys are exactly the intervention
    layer's DEFAULT_ERROR_TYPES - the two layers agree on what an error type is."""
    profile = _run(_result([
        _phone("phonological_substitution", "t", "k"),
        _phone("phonological_omission", "d", None),
        {"type": "visual_reversal", "word": "bed", "reliability": "candidate"},
        {"type": "whole_word_guessing", "word": "house", "reliability": "candidate"},
        {"type": "hesitation", "word": "worm", "reliability": "medium"},
        {"type": "repetition", "heard": "pulled", "reliability": "medium"},
        {"type": "omission", "word": "big", "reliability": "medium"},
        {"type": "word_substitution", "word": "was", "heard": "saw", "reliability": "medium"},
        {"type": "insertion", "heard": "right", "reliability": "medium"},
    ]))

    assert set(profile["error_profile"]) == set(DEFAULT_ERROR_TYPES)
    assert dict(profile["error_profile"]) == {
        "phonological_substitution": 2, "visual_reversal": 1, "whole_word_guessing": 1,
        "hesitation": 1, "repetition": 1, "omission": 1,
    }


def test_excluded_types_still_reach_on_segment_done_unchanged():
    """Excluding them from the profile tally must not strip them from the segment result
    itself - the intervention layer and any reporting still see the raw labels."""
    seen = []
    session = ReadingSession(
        _FakePipeline([_result([{"type": "insertion", "heard": "x", "reliability": "medium"}])]),
        on_segment_done=lambda res, profile: seen.append(res),
    )
    session.process_segment("seg_0", None, "reference text")
    assert [c["type"] for c in seen[0]["candidate_errors"]] == ["insertion"]
