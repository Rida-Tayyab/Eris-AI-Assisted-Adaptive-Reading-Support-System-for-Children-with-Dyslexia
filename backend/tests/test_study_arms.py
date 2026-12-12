"""EVAL-2: each child is in one arm of the adaptive-vs-fixed comparison, for all their sessions,
and the arm is in the stored data. Fixtures (api, db_engine, child_id) are in conftest.py.
"""
import json
import random

import pytest
from eris_intervention.types import POLICIES
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.config import get_config, get_settings
from app.db.enums import StudyArm, StudyArmSource
from app.db.models import Child
from app.interventions import arms
from tests.reading_helpers import SKILLS, add_assessment, count_rows, free_port
from tests.test_reading_segments_api import _err, _stored, _submit


class _Draws:
    """Stands in for the random source: hands out the given numbers, then fails."""

    def __init__(self, *values: float) -> None:
        self.values = list(values)

    def random(self) -> float:
        assert self.values, "the arm was drawn again"
        return self.values.pop(0)


@pytest.fixture
def randomised(monkeypatch):
    """Random assignment as in normal running (the suite otherwise forces adaptive)."""
    monkeypatch.delenv("ERIS_FORCE_ARM", raising=False)


def _start(api, child_id, **body):
    return api.post("/reading-sessions", json={"child_id": child_id, **body})


def _close(api, started) -> None:
    session_id = started.json()["reading_session_id"]
    assert api.post(f"/reading-sessions/{session_id}/close").status_code == 200


def _arm(db_engine, child_id) -> tuple:
    with db_engine.connect() as conn:
        return tuple(conn.execute(text(
            "SELECT study_arm, study_arm_source, study_arm_assigned_at FROM children "
            "WHERE id = :c"
        ), {"c": child_id}).one())


def _session_policies(db_engine, child_id) -> list[tuple]:
    """(policy column, policy in the stored controller settings) per session, oldest first."""
    with db_engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(
            "SELECT policy, controller_state_json -> 'settings' ->> 'policy' "
            "FROM reading_sessions WHERE child_id = :c ORDER BY id"
        ), {"c": child_id})]


# --- the assignment itself (no database) -----------------------------------------------------


def test_the_arms_are_the_engines_two_policies():
    assert {a.value for a in StudyArm} == set(POLICIES)


def test_the_share_of_the_fixed_arm_comes_from_the_config(randomised, monkeypatch):
    share = get_config()["study"]["fixed_arm_share"]
    assert share == 0.5
    monkeypatch.setattr(arms, "_RNG", _Draws(share - 0.001, share))
    below, at = Child(), Child()

    assert arms.arm_for_child(below) == "fixed"
    assert arms.arm_for_child(at) == "adaptive"
    assert below.study_arm_source is at.study_arm_source is StudyArmSource.RANDOM


def test_random_assignment_uses_both_arms(randomised, monkeypatch):
    monkeypatch.setattr(arms, "_RNG", random.Random(1))
    assigned = [arms.arm_for_child(Child()) for _ in range(1000)]
    assert 440 < assigned.count("fixed") < 560
    assert assigned.count("fixed") + assigned.count("adaptive") == 1000


@pytest.mark.parametrize("share", [-0.1, 1.5, "0.5", True, None])
def test_a_bad_share_is_refused(share):
    with pytest.raises(ValueError):
        arms.fixed_arm_share({"study": {"fixed_arm_share": share}})


def test_a_child_with_an_arm_is_never_drawn_again(randomised, monkeypatch):
    monkeypatch.setattr(arms, "_RNG", _Draws())  # any draw fails
    child = Child(study_arm=StudyArm.FIXED, study_arm_source=StudyArmSource.RANDOM)

    assert arms.arm_for_child(child) == "fixed"
    assert arms.arm_for_child(child, requested="fixed") == "fixed"
    with pytest.raises(arms.ArmConflict):
        arms.arm_for_child(child, requested="adaptive")
    assert child.study_arm is StudyArm.FIXED


def test_a_misspelt_forced_arm_stops_the_app_instead_of_randomising(monkeypatch):
    monkeypatch.setenv("ERIS_FORCE_ARM", "adaptve")
    with pytest.raises(ValueError, match="ERIS_FORCE_ARM"):
        get_settings()
    monkeypatch.setenv("ERIS_FORCE_ARM", "")
    assert get_settings().force_arm is None


# --- through the API, read back from the database ---------------------------------------------


@pytest.mark.parametrize("draw, arm", [(0.0, "fixed"), (0.99, "adaptive")])
def test_a_new_child_gets_one_arm_and_keeps_it(
    api, db_engine, child_id, randomised, monkeypatch, draw, arm,
):
    add_assessment(db_engine, child_id, SKILLS)
    assert _arm(db_engine, child_id) == (None, None, None)
    monkeypatch.setattr(arms, "_RNG", _Draws(draw))  # exactly one draw for three sessions

    for _ in range(3):
        started = _start(api, child_id)
        assert started.status_code == 201, started.text
        _close(api, started)

    stored_arm, source, assigned_at = _arm(db_engine, child_id)
    assert (stored_arm, source) == (arm, "random") and assigned_at is not None
    assert _session_policies(db_engine, child_id) == [(arm, arm)] * 3


def test_the_arm_is_what_the_session_actually_runs(
    api, db_engine, child_id, randomised, monkeypatch,
):
    add_assessment(db_engine, child_id, SKILLS)
    monkeypatch.setattr(arms, "_RNG", _Draws(0.0))  # the fixed arm
    session_id = _start(api, child_id).json()["reading_session_id"]
    _, before, _, _, _ = _stored(db_engine, child_id, session_id)

    _submit(api, session_id, "seg-1", [_err("repetition")])
    _submit(api, session_id, "seg-2", [])

    _, after, snapshot, records, _ = _stored(db_engine, child_id, session_id)
    assert snapshot["settings"]["policy"] == "fixed"
    assert [r.outcome.value for r in records] == ["resolved"]
    assert after == before  # the fixed arm learns nothing


def test_forcing_an_arm_for_testing_is_recorded_as_forced_and_then_kept(
    api, db_engine, child_id, randomised, monkeypatch,
):
    add_assessment(db_engine, child_id, SKILLS)
    monkeypatch.setattr(arms, "_RNG", _Draws())

    _close(api, _start(api, child_id, policy="fixed"))
    first_arm = _arm(db_engine, child_id)
    _close(api, _start(api, child_id))                  # the app sends no policy
    _close(api, _start(api, child_id, policy="fixed"))  # saying it again is fine

    assert first_arm[:2] == ("fixed", "forced")
    assert _arm(db_engine, child_id) == first_arm
    assert _session_policies(db_engine, child_id) == [("fixed", "fixed")] * 3


def test_the_other_policy_is_refused_for_a_child_who_has_an_arm(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)
    _close(api, _start(api, child_id, policy="adaptive"))
    before = _arm(db_engine, child_id)

    refused = _start(api, child_id, policy="fixed")

    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "arm_conflict"
    assert refused.json()["detail"]["study_arm"] == "adaptive"
    assert count_rows(db_engine, "reading_sessions") == 1
    assert _arm(db_engine, child_id) == before


def test_the_environment_can_force_new_children_but_never_moves_an_assigned_one(
    api, db_engine, child_id, monkeypatch,
):
    add_assessment(db_engine, child_id, SKILLS)
    monkeypatch.setenv("ERIS_FORCE_ARM", "fixed")
    _close(api, _start(api, child_id))
    assert _arm(db_engine, child_id)[:2] == ("fixed", "forced")

    monkeypatch.setenv("ERIS_FORCE_ARM", "adaptive")
    _close(api, _start(api, child_id))

    assert _arm(db_engine, child_id)[:2] == ("fixed", "forced")
    assert _session_policies(db_engine, child_id) == [("fixed", "fixed")] * 2


def test_a_start_that_is_refused_assigns_nothing(api, db_engine, child_id, randomised):
    refused = _start(api, child_id)  # no assessment yet

    assert refused.json()["detail"]["code"] == "assessment_required"
    assert _arm(db_engine, child_id) == (None, None, None)


def test_the_apps_reply_does_not_say_which_arm_the_child_is_in(api, db_engine, child_id):
    add_assessment(db_engine, child_id, SKILLS)

    reply = json.dumps(_start(api, child_id).json())

    for hidden in ("policy", "study_arm", "adaptive", '"fixed"'):
        assert hidden not in reply, hidden


def test_the_database_refuses_an_arm_without_a_source(db_engine, child_id):
    with pytest.raises(IntegrityError), db_engine.begin() as conn:
        conn.execute(
            text("UPDATE children SET study_arm = 'fixed' WHERE id = :c"), {"c": child_id}
        )


def test_the_debug_tool_does_not_randomise_its_child(randomised, monkeypatch):
    """It shows the adaptive loop, so a random fixed arm would break what it shows."""
    from demo import reading_session as tool

    seen = {}

    def popen(command, cwd, env):
        seen.update(env)
        raise RuntimeError("not starting a server in this test")

    monkeypatch.setattr(tool.subprocess, "Popen", popen)
    url = "postgresql+psycopg://eris:x@localhost:1/eris_demo"

    with pytest.raises(RuntimeError, match="not starting"), tool.demo_server(url, free_port()):
        pass

    assert seen["ERIS_FORCE_ARM"] == "adaptive"
