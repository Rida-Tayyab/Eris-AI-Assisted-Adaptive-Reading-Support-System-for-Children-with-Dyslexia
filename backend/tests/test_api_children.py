"""ASM-13: the child setup routes (POST /children, GET /children, GET /children/{id}), against
the test database. Assessments are run end to end with the scripted child and worker."""
from datetime import date, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.api import children
from app.config import get_config
from tests.test_api_sessions import _client, _new_child, sim

TODAY = date.today()
CONFIG = get_config()
GRADES = sorted(int(g) for g in CONFIG["stage4"]["wpm_benchmark_by_grade"])


def _body(**change) -> dict:
    return {"display_name": "Ali", "birth_date": "2018-05-04", "grade": 2,
            "consent_audio": False, **change}


def _count(engine: Engine, table: str) -> int:
    with engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


@pytest.fixture
def api(db_engine: Engine):
    with _client(db_engine) as client:
        yield client


# --- Add, list, get ------------------------------------------------------------------------------


def test_a_child_is_added_listed_and_got(api, db_engine):
    added = api.post("/children", json=_body(display_name="  Ali  ", consent_audio=True))
    assert added.status_code == 201, added.text
    child = added.json()
    assert child == {"id": child["id"], "display_name": "Ali", "birth_date": "2018-05-04",
                     "grade": 2, "consent_audio": True}

    second = api.post("/children", json=_body(display_name="Sara", grade=4)).json()
    assert api.get("/children").json() == [child, second]  # oldest added first, no extra fields

    got = api.get(f"/children/{child['id']}")
    assert got.status_code == 200
    assert got.json() == {**child, "has_assessment": False}


def test_consent_is_off_unless_given(api):
    body = _body()
    del body["consent_audio"]
    assert api.post("/children", json=body).json()["consent_audio"] is False


def test_every_child_goes_under_one_placeholder_parent(api, db_engine):
    _new_child(db_engine)  # a parent added another way is left alone
    for name in ("Ali", "Sara", "Omar"):
        api.post("/children", json=_body(display_name=name))
    with db_engine.connect() as conn:
        parents = conn.execute(text(
            "SELECT count(DISTINCT parent_id) FROM children c JOIN parents p ON p.id = c.parent_id"
            " WHERE p.email = :e"), {"e": children.LOCAL_PARENT_EMAIL}).scalar_one()
    assert parents == 1
    assert _count(db_engine, "parents") == 2


def test_an_unknown_child_is_not_found(api):
    for path in ("/children/999", "/children/999/learner-profile"):
        got = api.get(path)
        assert got.status_code == 404
        assert got.json()["detail"]["code"] == "child_not_found"


def test_the_list_is_empty_with_no_children(api):
    assert api.get("/children").json() == []


# --- has_assessment ------------------------------------------------------------------------------


def _add(api) -> int:
    return api.post("/children", json=_body()).json()["id"]


def _has_assessment(api, child: int) -> bool:
    return api.get(f"/children/{child}").json()["has_assessment"]


@pytest.fixture
def bank(db_engine: Engine) -> Engine:
    from app.seed.loader import load_seed
    from app.seed.validate import load_seed_data

    items, passages = load_seed_data()
    load_seed(db_engine, items, passages)
    return db_engine


@pytest.fixture
def seeded_api(bank: Engine):
    with _client(bank) as client:
        yield client


def test_has_assessment_turns_true_once_an_assessment_finishes(seeded_api):
    child = _add(seeded_api)
    assert _has_assessment(seeded_api, child) is False

    part = sim.run_session(seeded_api, child, sim.SCENARIOS["stage1_fail"], stop_after=3)
    assert _has_assessment(seeded_api, child) is False  # open, not finished

    out = sim.run_session(seeded_api, child, part["remaining"], session_id=part["session_id"])
    assert out["result"]["decision"]["reading_profile"] == "emerging_decoder"
    assert _has_assessment(seeded_api, child) is True
    # The same rule as the learner profile: true means it is there.
    assert seeded_api.get(f"/children/{child}/learner-profile").status_code == 200


def test_an_assessment_that_heard_no_speech_leaves_it_false(seeded_api):
    """No speech: a microphone problem, nobody is placed, so the app must not offer a result
    that is not there."""
    child = _add(seeded_api)
    out = sim.run_session(seeded_api, child, sim.SCENARIOS["no_response"])
    assert out["result"]["decision"]["assessment_outcome"] == "insufficient_data"
    assert _has_assessment(seeded_api, child) is False
    profile = seeded_api.get(f"/children/{child}/learner-profile")
    assert profile.json()["detail"]["code"] == "assessment_required"


def test_a_child_added_here_can_be_assessed_and_start_reading(seeded_api):
    child = _add(seeded_api)
    sim.run_session(seeded_api, child, sim.SCENARIOS["independent_good"])
    started = seeded_api.post("/reading-sessions", json={"child_id": child})
    assert started.status_code == 201, started.text


# --- Bad data: 422, nothing stored ---------------------------------------------------------------


@pytest.mark.parametrize("change", [
    {"grade": GRADES[0] - 1},
    {"grade": GRADES[-1] + 1},
    {"grade": "two"},
    {"birth_date": (TODAY + timedelta(days=1)).isoformat()},
    {"birth_date": (children.earliest_birth_date(TODAY) - timedelta(days=1)).isoformat()},
    {"birth_date": "2019-02-30"},
    {"birth_date": "05/04/2018"},
    {"display_name": ""},
    {"display_name": "   "},
    {"display_name": "x" * (children.DISPLAY_NAME_MAX + 1)},
    {"parent_id": 1},
    {"has_assessment": True},
], ids=lambda change: next(iter(change)) + "=" + str(next(iter(change.values())))[:12])
def test_bad_data_is_refused_and_nothing_is_stored(api, db_engine, change):
    got = api.post("/children", json=_body(**change))
    assert got.status_code == 422, got.text
    assert _count(db_engine, "children") == 0
    assert _count(db_engine, "parents") == 0


@pytest.mark.parametrize("field", ["display_name", "birth_date", "grade"])
def test_a_missing_field_is_refused(api, field):
    body = _body()
    del body[field]
    assert api.post("/children", json=body).status_code == 422


def test_the_edges_are_accepted(api):
    for change in ({"grade": GRADES[0]}, {"grade": GRADES[-1]},
                   {"birth_date": TODAY.isoformat()},
                   {"birth_date": children.earliest_birth_date(TODAY).isoformat()},
                   {"display_name": "x" * children.DISPLAY_NAME_MAX}):
        assert api.post("/children", json=_body(**change)).status_code == 201, change


def test_the_rules_come_from_the_config():
    assert children.grades() == GRADES
    years = CONFIG["child_setup"]["max_age_years"]
    assert children.earliest_birth_date(date(2026, 12, 7)) == date(2026 - years, 12, 7)


def test_feb_29_counts_back_as_the_app_does():
    """mobile/src/children/form.ts uses JavaScript's Date, which rolls Feb 29 of a year without
    one on to Mar 1."""
    years = CONFIG["child_setup"]["max_age_years"]
    leap = date(2028, 2, 29)
    expected = (date(2028 - years, 2, 29) if (2028 - years) % 4 == 0
                else date(2028 - years, 3, 1))
    assert children.earliest_birth_date(leap) == expected


def test_the_routes_are_in_the_openapi_schema(api):
    schema = api.get("/openapi.json").json()
    assert {"/children", "/children/{child_id}", "/children/{child_id}/learner-profile"} <= set(
        schema["paths"])
    assert set(schema["paths"]["/children"]) == {"get", "post"}
    shapes = schema["components"]["schemas"]
    # The names and fields mobile/src/api/provisional.ts already uses.
    assert set(shapes["NewChild"]["properties"]) == {"display_name", "birth_date", "grade",
                                                      "consent_audio"}
    assert set(shapes["Child"]["properties"]) == {"id", "display_name", "birth_date", "grade",
                                                   "consent_audio"}
    assert set(shapes["ChildDetail"]["properties"]) == set(shapes["Child"]["properties"]) | {
        "has_assessment"}
