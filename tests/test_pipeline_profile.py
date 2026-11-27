"""tests/test_pipeline_profile.py - ReadingSession's error_profile counts only the six error types.

word_substitution and insertion are raw pipeline labels (eris/error_types.NON_ERROR_TYPES),
not error types, so they must not appear in the error profile - the same rule the
intervention layer applies. Drives the real ReadingSession with a fake pipeline that
returns canned segment results, so no ASR/phone models are loaded.
"""
from eris.pipeline import ReadingSession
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


def test_far_substitution_alone_leaves_error_profile_empty():
    """A far substitution with no specific pattern emits only word_substitution - nothing
    in the error profile, but the word is still in word_status."""
    profile = _run(_result(
        candidate_errors=[{"type": "word_substitution", "word": "quick", "heard": "quiet",
                           "reliability": "medium"}],
        word_events=[{"word": "quick", "word_index": 0, "status": "substituted",
                      "near_miss": False}],
    ))
    assert dict(profile["error_profile"]) == {}
    assert profile["word_status"]["substituted"] == 1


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
