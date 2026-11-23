"""tests/test_prioritization.py - SCRUM-69: error prioritization.

Checks the six testable properties in docs/intervention-prioritization.md, plus the score
parts, tie-breaks, the severity guard, validation and the config section.
Acceptance: "higher-priority errors are considered first".
"""
import itertools
import random

import pytest

from eris.assessment_config import DEFAULT_CONFIG_PATH, load_assessment_config
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.prioritization import (
    ERROR_TYPE_SKILLS,
    PRIORITY_COMPONENTS,
    ErrorTypeEvidence,
    rank_error_types,
    session_evidence,
    skill_weakness,
    validate_max_interventions,
    validate_priority_weights,
)
from eris_intervention.session_bridge import InterventionController
from eris_intervention.settings import intervention_settings
from eris_intervention.types import DEFAULT_ERROR_TYPES, new_learner_state

WEIGHTS = {"skill_weakness": 0.4, "session_evidence": 0.4, "reliability": 0.2, "severity": 0.0}
ONLY = {c: {k: (1.0 if k == c else 0.0) for k in PRIORITY_COMPONENTS}
        for c in ("skill_weakness", "session_evidence", "reliability")}
ALL_ELIGIBLE = {et: ["x"] for et in DEFAULT_ERROR_TYPES}  # every type has something usable


def _err(error_type, word="w", reliability="medium"):
    return {"type": error_type, "word": word, "reliability": reliability}


def _seg(sid, errors):
    return {"segment_id": sid, "candidate_errors": errors}


def _controller(state=None, **kwargs):
    kwargs.setdefault("rng", random.Random(0))
    return InterventionController(
        state or new_learner_state(), new_learner_matrix(build_shared_matrix()), **kwargs,
    )


def _ev(error_type, detections=1, best="medium", share=0.0):
    return ErrorTypeEvidence(error_type, detections, best, share)


def _rank(evidence, skill_profile=None, weights=WEIGHTS, matrix=None, candidates=None):
    return rank_error_types(
        evidence,
        candidates_by_type=candidates or ALL_ELIGIBLE,
        skill_profile=skill_profile or new_learner_state()["skill_profile"],
        learner_matrix=matrix or {},
        weights=weights,
    )


# A segment where a different error type is "best" on each part of the score.
MIXED_SEGMENT = [
    _err("repetition", "the"),
    _err("omission", "big"),
    _err("phonological_substitution", "tug", reliability="high"),
    _err("phonological_substitution", "cat", reliability="high"),
]


# --- property 1: order-independent ---------------------------------------------------------

def test_result_does_not_depend_on_pipeline_order():
    results = set()
    for order in itertools.permutations(MIXED_SEGMENT):
        out = _controller(max_interventions_per_segment=3).on_segment_done(_seg("s1", list(order)))
        results.add(tuple(t["error_type"] for t in out))
    assert len(results) == 1, results


# --- property 2: monotonic ------------------------------------------------------------------

def _worse_variants(ev, skill_profile):
    """(evidence, skill_profile) pairs where exactly one part is worse for ev's type."""
    if ERROR_TYPE_SKILLS[ev.error_type]:
        stronger = dict(skill_profile)
        for s in ERROR_TYPE_SKILLS[ev.error_type]:
            stronger[s] = min(1.0, stronger[s] + 0.3)
        yield ev, stronger
    if ev.detections > 1:
        yield _ev(ev.error_type, ev.detections - 1, ev.best_reliability,
                  ev.earlier_segment_share), skill_profile
    if ev.earlier_segment_share > 0:
        yield _ev(ev.error_type, ev.detections, ev.best_reliability, 0.0), skill_profile
    if ev.best_reliability == "high":
        yield _ev(ev.error_type, ev.detections, "medium", ev.earlier_segment_share), skill_profile


def test_making_one_part_worse_never_raises_rank():
    profile = {"letter_sound": 0.3, "sight_word": 0.6, "nonword_decoding": 0.4, "blending": 0.5}
    base = [
        _ev("phonological_substitution", 2, "high", 0.5),
        _ev("whole_word_guessing", 3, "medium", 1.0),
        _ev("repetition", 2, "high", 0.5),
        _ev("omission", 1, "medium", 0.0),
    ]
    before = _rank(base, profile)
    checked = 0
    for i, ev in enumerate(base):
        for worse_ev, worse_profile in _worse_variants(ev, profile):
            after = _rank(base[:i] + [worse_ev] + base[i + 1:], worse_profile)
            assert after.index(ev.error_type) >= before.index(ev.error_type), (
                ev.error_type, worse_ev, before, after,
            )
            checked += 1
    assert checked >= 8  # every part was actually exercised


# --- property 3: capped ---------------------------------------------------------------------

@pytest.mark.parametrize("cap", [1, 2])
def test_never_more_than_the_cap_and_the_rest_are_counted(cap):
    state = new_learner_state()
    c = _controller(state, max_interventions_per_segment=cap)
    out = c.on_segment_done(_seg("s1", MIXED_SEGMENT))

    assert len(out) == cap
    assert len(c._pending) == cap
    assert len(state["intervention_history"]) == cap
    # Every competing type is still counted once, triggered or not.
    for et in ("repetition", "omission", "phonological_substitution"):
        assert state["error_profile"][et] == 1, (et, state["error_profile"])


def test_default_cap_comes_from_config_and_is_one():
    c = _controller()
    assert c.max_interventions_per_segment == 1
    assert len(c.on_segment_done(_seg("s1", MIXED_SEGMENT))) == 1


# --- property 4: deterministic --------------------------------------------------------------

def test_same_inputs_same_ranking():
    runs = [
        [t["error_type"] for t in
         _controller(max_interventions_per_segment=3).on_segment_done(_seg("s1", MIXED_SEGMENT))]
        for _ in range(3)
    ]
    assert runs[0] == runs[1] == runs[2]


# --- property 5: separable ------------------------------------------------------------------

def test_reliability_weight_alone_ranks_by_reliability():
    ranked = _rank([_ev("repetition", best="medium"), _ev("omission", best="high")],
                   weights=ONLY["reliability"])
    assert ranked[0] == "omission"


def test_skill_weight_alone_ranks_by_skill_weakness():
    profile = {"letter_sound": 0.9, "sight_word": 0.5, "nonword_decoding": 0.1, "blending": 0.9}
    ranked = _rank([_ev("phonological_substitution", 3, "high", 1.0),
                    _ev("whole_word_guessing", 1, "medium", 0.0)],
                   skill_profile=profile, weights=ONLY["skill_weakness"])
    assert ranked[0] == "whole_word_guessing"  # nonword_decoding 0.1 is the weakest skill


def test_session_weight_alone_ranks_by_session_evidence():
    ranked = _rank([_ev("repetition", 1, "high", 0.0), _ev("omission", 3, "medium", 1.0)],
                   weights=ONLY["session_evidence"])
    assert ranked[0] == "omission"


# --- property 6: eligibility ----------------------------------------------------------------

def test_type_with_no_usable_intervention_never_takes_a_slot(monkeypatch):
    state = new_learner_state()
    c = _controller(state)
    original = c.actionable_candidates
    monkeypatch.setattr(
        c, "actionable_candidates",
        lambda et: [] if et == "phonological_substitution" else original(et),
    )
    out = c.on_segment_done(_seg("s1", MIXED_SEGMENT))
    assert [t["error_type"] for t in out] != ["phonological_substitution"]
    assert len(out) == 1
    assert state["error_profile"]["phonological_substitution"] == 1  # still counted


def test_selector_only_picks_from_actionable_candidates(monkeypatch):
    """Extension point: the same list feeds ranking and selection (SCRUM-71 hooks in here)."""
    c = _controller(epsilon=1.0)  # always explore, i.e. pick at random from the pool
    monkeypatch.setattr(c, "actionable_candidates", lambda et: ["sentence_shortening"])
    out = c.on_segment_done(_seg("s1", [_err("repetition")]))
    assert out[0]["intervention_id"] == "sentence_shortening"


# --- score parts and session evidence across segments ---------------------------------------

def test_skill_weakness_uses_mapped_skills_or_neutral():
    profile = {"letter_sound": 0.2, "sight_word": 0.5, "nonword_decoding": 0.5, "blending": 0.6}
    assert skill_weakness("phonological_substitution", profile) == pytest.approx(0.6)
    assert skill_weakness("repetition", profile) == 0.5  # no mapped skill


def test_session_evidence_caps_detections_at_three():
    assert session_evidence(_ev("repetition", detections=3)) == session_evidence(
        _ev("repetition", detections=9)
    )


def test_type_seen_earlier_in_session_is_preferred():
    c = _controller()
    c.on_segment_done(_seg("s1", [_err("repetition")]))
    out = c.on_segment_done(_seg("s2", [_err("omission"), _err("repetition")]))
    assert out[0]["error_type"] == "repetition"


def test_session_evidence_counts_types_that_lost_the_cap():
    c = _controller()
    c.on_segment_done(_seg("s1", MIXED_SEGMENT))  # only one type wins, all three count
    assert c._type_segment_counts == {
        "repetition": 1, "omission": 1, "phonological_substitution": 1,
    }


# --- R5 tie-breaks --------------------------------------------------------------------------

def test_tie_broken_by_expected_benefit():
    """Equal scores; omission's best estimate (0.5 neutral) beats repetition's (0.40)."""
    matrix = new_learner_matrix(build_shared_matrix())
    candidates = {"repetition": matrix["repetition"], "omission": matrix["omission"]}
    ranked = _rank([_ev("repetition"), _ev("omission")], matrix=matrix,
                   candidates={k: list(v) for k, v in candidates.items()})
    assert ranked == ["omission", "repetition"]


def test_full_tie_falls_back_to_fixed_order():
    ranked = _rank([_ev("omission"), _ev("repetition")])  # same score, same benefit
    assert ranked == ["repetition", "omission"]  # DEFAULT_ERROR_TYPES order


# --- severity guard (SCRUM-64 not implemented yet) ------------------------------------------

def test_positive_severity_weight_without_severity_values_raises():
    weights = dict(WEIGHTS, severity=0.1)
    with pytest.raises(ValueError, match="severity"):
        _rank([_ev("repetition")], weights=weights)
    c = _controller(priority_weights=weights)
    with pytest.raises(ValueError, match="severity"):
        c.on_segment_done(_seg("s1", [_err("repetition")]))


# --- validation and config ------------------------------------------------------------------

@pytest.mark.parametrize("bad", [
    {"skill_weakness": 1.0},                                        # missing keys
    dict(WEIGHTS, extra=1.0),                                       # unknown key
    dict(WEIGHTS, reliability=-0.1),                                # negative
    dict(WEIGHTS, reliability=True),                                # bool
    {k: 0.0 for k in PRIORITY_COMPONENTS},                          # all zero
])
def test_invalid_weights_rejected(bad):
    with pytest.raises(ValueError):
        validate_priority_weights(bad)


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, "1"])
def test_invalid_cap_rejected(bad):
    with pytest.raises(ValueError):
        validate_max_interventions(bad)


def test_project_config_has_the_approved_provisional_values():
    config = load_assessment_config(DEFAULT_CONFIG_PATH)
    assert intervention_settings(config) == {
        "max_interventions_per_segment": 1,
        "priority_weights": {"skill_weakness": 0.4, "session_evidence": 0.4,
                             "reliability": 0.2, "severity": 0.0},
    }
    assert "intervention.max_interventions_per_segment" in config["provisional"]
    assert "intervention.priority_weights" in config["provisional"]


def test_missing_config_section_raises():
    with pytest.raises(KeyError):
        intervention_settings({"error_signals": {}})
