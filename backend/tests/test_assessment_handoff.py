"""ASM-11: the first reading session starts from what the assessment found.

A real assessment is run through the API (the scripted child, scripts/simulate_session.py, as
in test_api_sessions.py), then a reading session is started for the same child.
"""
import json
from collections.abc import Iterator
from pathlib import Path

import jsonschema
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.interventions.persistence import load_learner
from app.reading.passages import tier_for
from app.seed.loader import load_seed
from app.seed.validate import load_seed_data
from tests.reading_helpers import SKILLS, add_assessment
from tests.test_api_sessions import _client, _new_child, sim

_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "docs" / "profile-schema.json").read_text("utf-8")
)
LEARNER_PROFILE_SCHEMA = {"$ref": "#/$defs/LearnerProfile", "$defs": _SCHEMA["$defs"]}
BLUEPRINT_KEYS = set(_SCHEMA["$defs"]["LearnerProfile"]["required"])

# Placements at different passage levels, so the passage check cannot pass by chance.
PLACEMENTS = ["stage1_fail", "stage2_fail", "stage4_fail", "independent_good"]


@pytest.fixture
def bank(db_engine: Engine) -> Engine:
    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def app(bank: Engine) -> Iterator[TestClient]:
    with _client(bank) as client:
        yield client


def _assess(app: TestClient, child: int, scenario: str) -> dict:
    """One finished assessment; its learner profile."""
    out = sim.run_session(app, child, sim.SCENARIOS[scenario])
    assert out["result"]["learner_profile_updated"] is True
    return out["result"]


# --- reading session start ----------------------------------------------------------------------


def test_the_first_reading_session_follows_the_learner_profile(bank, app):
    tiers = set()
    for scenario in PLACEMENTS:
        child = _new_child(bank)
        result = _assess(app, child, scenario)
        profile = result["learner_profile"]

        started = app.post("/reading-sessions", json={"child_id": child})

        assert started.status_code == 201, started.text
        body = started.json()
        assert body["learner_state_source"] == "assessment"
        assert body["reading_environment"] == profile["reading_environment"]
        passage = app.get(f"/reading-sessions/{body['reading_session_id']}/passage").json()
        assert passage["passage_id"] == body["passage_id"]
        assert passage["level"] == tier_for(profile["passage_level"])
        tiers.add(passage["level"])
        # The engine is seeded from this assessment's skill profile.
        with Session(bank) as db:
            state, _ = load_learner(db, child)
        skills = result["skill_profile"]["skills"]
        for name in ("blending", "sight_word"):
            if skills[name] is not None and skills[name]["score"] is not None:
                assert state["skill_profile"][name] == skills[name]["score"]
    assert len(tiers) > 1, tiers


def test_the_display_settings_are_the_ones_the_profile_builder_chose(bank, app):
    child = _new_child(bank)
    profile = _assess(app, child, "stage2_fail")["learner_profile"]
    environment = app.post("/reading-sessions", json={"child_id": child}).json()[
        "reading_environment"
    ]
    assert set(environment) == {
        "text_complexity", "reading_unit_size", "max_sentence_words", "illustration_density",
        "font_size_pt", "letter_spacing", "activity_type",
    }
    assert environment["text_complexity"] == profile["passage_level"]


def test_a_reading_session_without_an_assessment_is_409(bank, app):
    child = _new_child(bank)
    response = app.post("/reading-sessions", json={"child_id": child})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "assessment_required"


def test_a_later_reading_session_keeps_the_display_settings(bank, app):
    child = _new_child(bank)
    profile = _assess(app, child, "stage3_fail")["learner_profile"]
    first = app.post("/reading-sessions", json={"child_id": child}).json()
    assert app.post(f"/reading-sessions/{first['reading_session_id']}/close").status_code == 200

    second = app.post("/reading-sessions", json={"child_id": child}).json()

    assert second["learner_state_source"] == "saved"
    assert second["reading_environment"] == profile["reading_environment"]


def test_saved_state_without_a_placed_profile_has_no_display_settings(api, db_engine, child_id):
    # An assessment row without a profile_json (the reading tests' fixture) places the child
    # for the engine, but has no reading environment to send.
    add_assessment(db_engine, child_id, SKILLS)
    body = api.post("/reading-sessions", json={"child_id": child_id}).json()
    assert body["learner_state_source"] == "assessment"
    assert body["reading_environment"] is None


# --- GET /children/{id}/learner-profile -----------------------------------------------------------


@pytest.mark.parametrize("scenario", ["stage1_fail", "independent_good"])
def test_the_learner_profile_route_returns_the_blueprint_profile(bank, app, scenario):
    child = _new_child(bank)
    profile = _assess(app, child, scenario)["learner_profile"]

    got = app.get(f"/children/{child}/learner-profile")

    assert got.status_code == 200, got.text
    body = got.json()
    assert body == profile
    assert set(body) == BLUEPRINT_KEYS
    jsonschema.validate(body, LEARNER_PROFILE_SCHEMA)
    # What the app reads: level, focus and reading environment.
    assert body["reading_profile"] and body["instructional_focus"]
    assert body["reading_environment"]["text_complexity"] == body["passage_level"]


def test_the_learner_profile_route_before_an_assessment_is_404(bank, app):
    child = _new_child(bank)
    got = app.get(f"/children/{child}/learner-profile")
    assert got.status_code == 404
    assert got.json()["detail"]["code"] == "assessment_required"


def test_an_assessment_that_placed_nobody_has_no_learner_profile(bank, app):
    child = _new_child(bank)
    sim.run_session(app, child, sim.SCENARIOS["no_response"])  # no speech: a microphone problem
    got = app.get(f"/children/{child}/learner-profile")
    assert got.status_code == 404
    assert got.json()["detail"]["code"] == "assessment_required"


def test_the_learner_profile_of_an_unknown_child_is_404(bank, app):
    got = app.get("/children/999999/learner-profile")
    assert got.status_code == 404
    assert got.json()["detail"]["code"] == "child_not_found"


def test_the_learner_profile_route_is_in_the_openapi_schema(app):
    paths = app.get("/openapi.json").json()["paths"]
    route = paths["/children/{child_id}/learner-profile"]["get"]
    ref = route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/LearnerProfile")
