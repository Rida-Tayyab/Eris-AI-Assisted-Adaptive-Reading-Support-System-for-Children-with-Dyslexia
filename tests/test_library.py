"""tests/test_library.py - SCRUM-72 intervention library schema.

Acceptance: every intervention has enough metadata for filtering and selection, and the
library stays consistent with eligibility.ELIGIBLE_INTERVENTIONS (the source of truth for
eligibility) without duplicating it.
"""
from dataclasses import FrozenInstanceError, replace

import pytest

from eris_intervention.eligibility import ELIGIBLE_INTERVENTIONS
from eris_intervention.library import (
    DELIVERIES,
    INTERVENTION_LIBRARY,
    INTRUSIVENESS_LEVELS,
    MODALITIES,
    InterventionSpec,
    get_intervention,
    supported_error_types,
)
from eris_intervention.types import DEFAULT_SKILLS

ELIGIBLE_IDS = {i for ids in ELIGIBLE_INTERVENTIONS.values() for i in ids}


# --- completeness / consistency with eligibility.py -------------------------------------

def test_every_eligible_intervention_has_a_library_entry():
    missing = ELIGIBLE_IDS - set(INTERVENTION_LIBRARY)
    assert not missing, f"eligible but no metadata: {sorted(missing)}"


def test_every_library_entry_is_eligible_for_something():
    orphans = set(INTERVENTION_LIBRARY) - ELIGIBLE_IDS
    assert not orphans, f"in library but eligible for no error type: {sorted(orphans)}"


def test_entry_ids_match_their_keys():
    for key, spec in INTERVENTION_LIBRARY.items():
        assert spec.id == key


def test_supported_error_types_matches_eligibility_exactly():
    """Derived, not stored: rebuilding error_type -> ids from the library's view must give
    back exactly the sets in ELIGIBLE_INTERVENTIONS."""
    rebuilt = {et: set() for et in ELIGIBLE_INTERVENTIONS}
    for intervention_id in INTERVENTION_LIBRARY:
        for error_type in supported_error_types(intervention_id):
            rebuilt[error_type].add(intervention_id)
    assert rebuilt == {et: set(ids) for et, ids in ELIGIBLE_INTERVENTIONS.items()}


def test_supported_error_types_follows_eligibility_order():
    assert supported_error_types("sentence_shortening") == (
        "whole_word_guessing", "hesitation", "repetition", "omission",
    )


# --- every entry has the metadata later tickets filter/rank by ---------------------------

@pytest.mark.parametrize("spec", INTERVENTION_LIBRARY.values(), ids=list(INTERVENTION_LIBRARY))
def test_entry_has_valid_metadata(spec):
    assert spec.label
    assert spec.modality in MODALITIES
    assert spec.delivery in DELIVERIES
    assert spec.intrusiveness in INTRUSIVENESS_LEVELS
    assert set(spec.target_skills) <= set(DEFAULT_SKILLS)
    assert isinstance(spec.reveals_word, bool)
    assert spec.cooldown_group


# --- structural facts (approved as not debatable) ----------------------------------------

def test_only_pronunciation_playback_reveals_the_word():
    assert {i for i, s in INTERVENTION_LIBRARY.items() if s.reveals_word} == {
        "pronunciation_playback"
    }


def test_requires_audio_is_derived_from_modality():
    assert {i for i, s in INTERVENTION_LIBRARY.items() if s.requires_audio} == {
        "phoneme_audio_cue", "pronunciation_playback",
    }


def test_layout_and_pacing_interventions_are_persistent_cues_are_transient():
    for spec in INTERVENTION_LIBRARY.values():
        expected = "persistent" if spec.modality in ("text_layout", "pacing") else "transient"
        assert spec.delivery == expected, spec.id


def test_pacing_pair_shares_a_cooldown_group():
    """Possibly the same intervention under two names (see library.py) - they must not
    be able to alternate around each other's cooldown."""
    assert (get_intervention("moving_word_highlight").cooldown_group
            == get_intervention("paced_word_highlight").cooldown_group)


# --- validation and lookup fail loudly ----------------------------------------------------

_VALID = INTERVENTION_LIBRARY["syllable_highlight"]


@pytest.mark.parametrize("field,value", [
    ("modality", "smell"),
    ("delivery", "sometimes"),
    ("intrusiveness", 4),
    ("target_skills", ("spelling",)),
    ("cooldown_group", ""),
])
def test_invalid_entry_is_rejected(field, value):
    with pytest.raises(ValueError):
        replace(_VALID, **{field: value})


def test_entries_are_immutable():
    with pytest.raises(FrozenInstanceError):
        _VALID.intrusiveness = 3


def test_unknown_intervention_raises():
    with pytest.raises(KeyError):
        get_intervention("no_such_intervention")
    with pytest.raises(KeyError):
        supported_error_types("no_such_intervention")


def test_spec_type_is_exported_for_type_hints():
    assert all(isinstance(s, InterventionSpec) for s in INTERVENTION_LIBRARY.values())
