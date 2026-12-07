"""RS-4: the session inspector. A reading session is run through the real API (the same calls
the app makes) against the real Postgres test database, then read back through /admin.

Acceptance: running a session end to end produces a trace a non-engineer can read and narrate,
and the child-facing build never serves it. Fixtures (api, db_engine, child_id) are in conftest.py.
"""
import json
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import InterventionHistoryEntry
from app.db.session import get_db
from app.interventions.persistence import load_learner
from app.main import create_app
from tests.test_reading_segments_api import _err, _session, _submit

FORBIDDEN_WORDS = ("dyslex", "diagnos", "disorder", "disabilit", "deficit", "impair")


@pytest.fixture
def admin(db_engine: Engine, monkeypatch) -> Iterator[TestClient]:
    """The same app and database as `api`, with the inspector switched on."""
    monkeypatch.setenv("ERIS_ADMIN_TRACE", "1")

    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as client:
        yield client


def _run_session(api, db_engine, child_id) -> int:
    """A short reading session: help that works, then help that does not, then close."""
    session_id = _session(api, db_engine, child_id)
    high = {"reliability": "high"}
    _submit(api, session_id, "seg-1", [_err("phonological_substitution", word="cat", **high)])
    _submit(api, session_id, "seg-2", [])  # the mistake did not come back
    _submit(api, session_id, "seg-3", [_err("repetition", word="the", **high)])
    _submit(api, session_id, "seg-4", [_err("repetition", word="the", **high)])  # it did
    assert api.post(f"/reading-sessions/{session_id}/close").status_code == 200
    return session_id


def _trace(admin, session_id) -> dict:
    response = admin.get(f"/admin/reading-sessions/{session_id}/trace.json")
    assert response.status_code == 200, response.text
    return response.json()


# --- not in the child-facing build -----------------------------------------------------------


def test_the_inspector_does_not_exist_unless_it_is_switched_on(api, admin, db_engine, child_id):
    """The same real session, asked for through the same three paths: served when the flag is
    on, 404 when it is not (an unknown session would 404 either way, so it proves nothing)."""
    session_id = _session(api, db_engine, child_id)
    for path in (
        "/admin/reading-sessions",
        f"/admin/reading-sessions/{session_id}/trace",
        f"/admin/reading-sessions/{session_id}/trace.json",
    ):
        assert admin.get(path).status_code == 200, path
        assert api.get(path).status_code == 404, path


def test_the_flag_is_off_by_default(monkeypatch):
    from app.config import get_settings

    monkeypatch.delenv("ERIS_ADMIN_TRACE", raising=False)
    assert get_settings().admin_trace is False
    for value in ("0", "false", "no", ""):
        monkeypatch.setenv("ERIS_ADMIN_TRACE", value)
        assert get_settings().admin_trace is False


def test_the_inspector_is_never_in_the_apps_api_schema(admin):
    """The app's generated client (npm run gen:api) is built from this schema."""
    paths = admin.get("/openapi.json").json()["paths"]
    assert not [p for p in paths if p.startswith("/admin")]


def test_the_childs_api_replies_carry_no_estimates_or_reasons(api, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    replies = [
        _submit(api, session_id, "seg-1", [_err("repetition", reliability="high")]),
        _submit(api, session_id, "seg-2", []),
        api.post(f"/reading-sessions/{session_id}/close"),
    ]
    for reply in replies:
        text_ = json.dumps(reply.json())
        for hidden in ("estimate", "explore", "exploit", "q_before", "q_after", "reward"):
            assert hidden not in text_, (hidden, text_)


# --- the trace of a real session -------------------------------------------------------------


def test_the_trace_follows_the_session_segment_by_segment(api, admin, db_engine, child_id):
    session_id = _run_session(api, db_engine, child_id)

    trace = _trace(admin, session_id)

    assert trace["session"]["id"] == session_id and trace["session"]["status"] == "closed"
    assert [s["position"] for s in trace["segments"]] == [0, 1, 2, 3]
    first, second, third, fourth = trace["segments"]
    assert [n["error_type"] for n in first["noticed"]] == ["phonological_substitution"]
    assert second["noticed"] == [] and second["actions"] == []

    [pick] = first["actions"]
    assert pick["error_type"] == "phonological_substitution" and pick["word"] == "cat"
    assert pick["intervention_label"]
    assert pick["mode"] in ("explore", "exploit")
    assert pick["estimate"] == next(
        o["estimate"] for o in pick["options"] if o["intervention_id"] == pick["intervention_id"]
    )
    # It was settled by the next, clean segment: the mistake did not come back.
    assert (pick["outcome"], pick["reward"], pick["settled_in_position"]) == ("recovered", 1.0, 1)
    assert pick["q_after"] > pick["q_before"] == pick["estimate"]

    [repeat_one] = third["actions"]
    assert (repeat_one["outcome"], repeat_one["reward"]) == ("recurred", 0.0)
    assert repeat_one["settled_in_position"] == 3 and repeat_one["q_after"] < repeat_one["q_before"]
    # The last pick had no segment after it: the session ended first.
    [last] = fourth["actions"]
    assert (last["outcome"], last["reward"], last["settled_in_position"]) == (
        "session_ended", None, None,
    )

    summary = trace["summary"]
    assert (summary["segments"], summary["errors_noticed"], summary["interventions"]) == (4, 3, 3)
    assert (summary["recovered"], summary["recurred"], summary["ended_before_known"]) == (1, 1, 1)
    assert summary["best_known"] + summary["tried_something_new"] == 3


def test_the_trace_agrees_with_what_the_loop_stored(api, admin, db_engine, child_id):
    session_id = _run_session(api, db_engine, child_id)
    actions = [a for s in _trace(admin, session_id)["segments"] for a in s["actions"]]

    with Session(db_engine) as db:
        history = list(db.scalars(
            select(InterventionHistoryEntry)
            .where(InterventionHistoryEntry.child_id == child_id)
            .order_by(InterventionHistoryEntry.position)
        ))
        _, matrix = load_learner(db, child_id)
    assert [(a["error_type"], a["intervention_id"], a["reward"]) for a in actions] == [
        (h.error_type.value, h.intervention_id, h.reward) for h in history
    ]
    # The only scored pick of its kind: its new estimate is the one now in the matrix.
    recovered = next(a for a in actions if a["outcome"] == "recovered")
    assert matrix[recovered["error_type"]][recovered["intervention_id"]] == recovered["q_after"]


def test_the_trace_says_whether_each_pick_was_best_known_or_a_try(
    api, admin, db_engine, child_id,
):
    session_id = _session(api, db_engine, child_id)
    for number in range(40):
        errors = [] if number % 2 else [_err("repetition", reliability="high")]
        _submit(api, session_id, f"seg-{number}", errors)

    actions = [a for s in _trace(admin, session_id)["segments"] for a in s["actions"]]

    modes = {a["mode"] for a in actions}
    assert modes == {"explore", "exploit"}, modes
    for action in actions:
        best = max(o["estimate"] for o in action["options"])
        if action["mode"] == "exploit":
            assert action["estimate"] == best
        assert action["best_known"]["estimate"] == best


def test_a_detection_that_got_no_help_says_why(api, admin, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    _submit(api, session_id, "seg-1", [
        _err("hesitation", reliability="high"),                # help is switched off for it
        _err("omission", reliability="low"),                   # not clear enough
        _err("visual_reversal", reliability="candidate"),      # needs review first
    ])

    [segment] = _trace(admin, session_id)["segments"]

    assert segment["actions"] == []
    assert {n["error_type"]: n["reason"] for n in segment["not_acted"]} == {
        "hesitation": "paused", "omission": "not_reliable", "visual_reversal": "not_reliable",
    }


def test_a_fixed_baseline_session_is_labelled_and_explained(api, admin, db_engine, child_id):
    """EVAL-1's comparison policy: no exploring, no learning, and the page must say so."""
    from tests.reading_helpers import SKILLS, add_assessment

    add_assessment(db_engine, child_id, SKILLS)
    started = api.post("/reading-sessions", json={"child_id": child_id, "policy": "fixed"})
    assert started.status_code == 201, started.text
    session_id = started.json()["reading_session_id"]
    _submit(api, session_id, "seg-1", [_err("repetition", reliability="high")])
    _submit(api, session_id, "seg-2", [])
    assert api.post(f"/reading-sessions/{session_id}/close").status_code == 200

    trace = _trace(admin, session_id)
    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text
    listing = admin.get("/admin/reading-sessions").text

    assert trace["settings"]["policy"] == "fixed"
    [pick] = trace["segments"][0]["actions"]
    assert (pick["mode"], pick["estimate"], pick["options"]) == ("fixed", None, [])
    assert (pick["outcome"], pick["reward"], pick["q_after"]) == ("recovered", 1.0, None)
    assert trace["summary"]["fixed_baseline"] == 1
    assert trace["summary"]["best_known"] == trace["summary"]["tried_something_new"] == 0
    assert "Fixed baseline session." in page and "Why: the fixed baseline." in page
    assert "all from the fixed baseline" in page
    assert "Result: it seemed to work." in page
    assert "Estimate for this option" not in page and "?" not in page.split("</style>")[1]
    assert "fixed baseline" in listing


def test_an_adaptive_session_says_so(api, admin, db_engine, child_id):
    session_id = _run_session(api, db_engine, child_id)

    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text

    assert _trace(admin, session_id)["settings"]["policy"] == "adaptive"
    assert "policy: adaptive" in page and "Fixed baseline session." not in page


# --- the page --------------------------------------------------------------------------------


def test_the_page_can_be_read_aloud_by_someone_who_never_saw_the_code(
    api, admin, db_engine, child_id,
):
    session_id = _run_session(api, db_engine, child_id)

    response = admin.get(f"/admin/reading-sessions/{session_id}/trace")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    page = response.text
    for sentence in (
        "For researchers and demos. Children never see this page.",
        f"Reading session {session_id}: how Eris chose",
        "Segment 1", "Segment 4",
        "What Eris noticed", "Swapped a sound", "Repeated a word",
        "Eris chose", "Estimated success",
        "Result: it seemed to work.", "Result: not this time.",
        "Result: unknown. The session ended before Eris could check.",
    ):
        assert sentence in page, sentence
    assert ("a deliberate try of something new" in page) or ("best-known choice" in page)
    lowered = page.lower()
    for word in FORBIDDEN_WORDS:
        assert word not in lowered, word
    # Nothing a person would have to decode: no internal ids, no raw outcome codes, no JSON.
    for jargon in ("session_ended", "intervention_id", "epsilon", "{\"", "NaN", "None"):
        assert jargon not in page, jargon


def test_words_a_child_read_are_shown_as_text_never_as_markup(api, admin, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    _submit(api, session_id, "seg-1", [
        _err("omission", word="<script>alert(1)</script>", reliability="high"),
    ])

    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text

    assert "<script" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "&amp;lt;" not in page  # escaped once, not twice


def test_the_page_is_not_kept_or_indexed(api, admin, db_engine, child_id):
    session_id = _run_session(api, db_engine, child_id)

    headers = admin.get(f"/admin/reading-sessions/{session_id}/trace").headers

    assert headers["cache-control"] == "no-store"
    assert headers["x-robots-tag"] == "noindex"
    assert "default-src 'none'" in headers["content-security-policy"]


def test_an_unfinished_session_shows_what_is_still_waiting(api, admin, db_engine, child_id):
    session_id = _session(api, db_engine, child_id)
    _submit(api, session_id, "seg-1", [_err("repetition", reliability="high")])

    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text

    assert "Result: waiting for the next segment." in page
    assert _trace(admin, session_id)["session"]["status"] == "in_progress"


def test_a_session_with_nothing_read_yet_has_an_empty_but_readable_page(
    api, admin, db_engine, child_id,
):
    session_id = _session(api, db_engine, child_id)

    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text

    assert "No segments have been read yet." in page


def test_a_session_from_before_the_trace_still_opens_and_says_so(api, admin, db_engine, child_id):
    session_id = _run_session(api, db_engine, child_id)
    with db_engine.begin() as conn:  # what such a session's stored state looks like
        conn.execute(text(
            "UPDATE reading_sessions SET controller_state_json = "
            "controller_state_json #- '{state,trace}' WHERE id = :id"
        ), {"id": session_id})

    trace = _trace(admin, session_id)
    page = admin.get(f"/admin/reading-sessions/{session_id}/trace").text

    assert trace["recorded_before_trace"] is True
    assert trace["summary"]["interventions"] == 3  # what was chosen is still known
    assert {a["outcome"] for s in trace["segments"] for a in s["actions"]} == {"not_recorded"}
    assert "ran before decisions were recorded" in page
    assert "Why: not recorded for this session." in page


def test_the_list_finds_the_session_to_open(api, admin, db_engine, child_id):
    assert "No reading sessions yet." in admin.get("/admin/reading-sessions").text
    session_id = _run_session(api, db_engine, child_id)

    page = admin.get("/admin/reading-sessions").text

    assert f"/admin/reading-sessions/{session_id}/trace" in page
    assert f"Session {session_id}" in page and f"Child #{child_id}" in page


@pytest.mark.parametrize("path", [
    "/admin/reading-sessions/999/trace", "/admin/reading-sessions/999/trace.json",
])
def test_an_unknown_session_is_404(admin, path):
    assert admin.get(path).status_code == 404
