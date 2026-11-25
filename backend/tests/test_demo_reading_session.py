"""SCRUM-133: the scripted demo (demo/reading_session.py), against real Postgres and a real
uvicorn server.

Acceptance: two runs from a fresh database give the same intervention sequence, and the
session's data is in Postgres afterwards. The demo wipes its database, so these tests use
their own, eris_test_demo, on the TEST_DATABASE_URL server (dropped afterwards). pg_engine
(conftest.py) gives the usual rule: skipped if Postgres is down, a failure under CI=true.
"""
import socket
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.enums import ReadingSessionStatus
from app.db.models import ReadingSession
from demo.reading_session import (
    SCRIPT,
    Api,
    build_segments,
    demo_server,
    load_passage,
    reset_demo_database,
    run_demo,
    run_session,
    seed_demo_child,
    sentence_words,
)
from tests.test_migrations import TEST_DATABASE_URL


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def demo_url(pg_engine) -> Iterator[str]:
    url = make_url(TEST_DATABASE_URL).set(database="eris_test_demo")
    yield url.render_as_string(hide_password=False)
    admin = create_engine(url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text('DROP DATABASE IF EXISTS "eris_test_demo" WITH (FORCE)'))
    admin.dispose()


# --- the script is against PASS_001's real words (no database) --------------------------------


def test_the_script_reads_every_sentence_of_pass_001_and_names_its_real_words():
    passage = load_passage()
    assert passage["title"] == "The Rat in the Cat"
    segments = build_segments(passage)
    assert " ".join(s.sentence for s in segments) == passage["text"]
    assert len({s.segment_id for s in segments}) == len(segments)
    scripted = 0
    for seg in segments:
        words = sentence_words(seg.sentence)
        for error in seg.candidate_errors:
            index = error.get("word_index", error.get("after_word_index"))
            assert words[index].lower() == (error.get("word") or error["heard"]).lower()
            scripted += 1
    assert scripted == sum(len(errors) for errors in SCRIPT.values()) > 0


def test_a_scripted_word_missing_from_its_sentence_is_refused():
    with pytest.raises(ValueError, match="scripted word 'dog' is not in 'The rat went under"):
        build_segments(load_passage(), {6: [{"type": "omission", "word": "dog", "heard": None,
                                             "reliability": "medium"}]})
    with pytest.raises(ValueError, match="names sentences"):
        build_segments(load_passage(), {99: []})


# --- guards before anything destructive -------------------------------------------------------


@pytest.mark.parametrize("name", ["eris", "eris_test", "postgres"])
def test_a_database_without_demo_in_its_name_is_never_wiped(name):
    # Port 1: if the guard ever failed, the connection would fail too - nothing is touched.
    url = f"postgresql+psycopg://eris:x@127.0.0.1:1/{name}"
    with pytest.raises(ValueError, match="must contain 'demo'"):
        reset_demo_database(url)
    with pytest.raises(ValueError, match="must contain 'demo'"):
        with demo_server(url, _free_port()):
            pass


def test_a_port_already_in_use_is_refused():
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        with pytest.raises(RuntimeError, match="already in use"):
            with demo_server("postgresql+psycopg://eris:x@127.0.0.1:1/eris_demo", port):
                pass


# --- acceptance --------------------------------------------------------------------------------


def test_two_fresh_runs_give_the_same_interventions_and_leave_the_data_in_postgres(demo_url):
    lines: list[str] = []
    first = run_demo(demo_url, _free_port(), out=lines.append)
    second = run_demo(demo_url, _free_port(), out=lambda _: None)

    assert second.sequence() == first.sequence()
    assert second.stored["records"] == first.stored["records"]
    assert second.fingerprint() == first.fingerprint()
    assert f"Sequence fingerprint: {first.fingerprint()}" in "\n".join(lines)

    # The data is in Postgres, read back independently of the API responses.
    n_segments = len(build_segments(load_passage()))
    assert first.stored["status"] == "closed" and first.stored["ended_at"] is not None
    assert [p for p, _ in first.stored["segments"]] == list(range(n_segments))
    assert len(first.stored["records"]) == first.closed["interventions_shown"] > 0
    assert first.closed["segments"] == n_segments
    assert first.stale_sessions_closed == []

    # The choice visibly changes: some error type gets a different intervention after its
    # first one did not help (recurred, reward 0.0).
    shown: dict[str, list[str]] = {}
    for _, interventions in first.sequence():
        for error_type, intervention_id, _ in interventions:
            shown.setdefault(error_type, []).append(intervention_id)
    assert any(len(set(ids)) > 1 for ids in shown.values()), shown
    assert any(r[3:] == ("resolved", 0.0) for r in first.stored["records"])
    assert any(r[3:] == ("resolved", 1.0) for r in first.stored["records"])


def test_a_session_left_open_by_an_earlier_run_is_closed_and_the_demo_still_runs(demo_url):
    """The wipe is not the only guard: a session still open (a run that crashed mid-way, with
    no wipe in between) is closed through the API, then the demo runs to the end."""
    engine = reset_demo_database(demo_url)
    try:
        child_id = seed_demo_child(engine)
        segments = build_segments(load_passage())
        with demo_server(demo_url, _free_port()) as base_url:
            api = Api(base_url)
            stale = api.expect("/reading-sessions", 201, {"child_id": child_id})
            api.expect(f"/reading-sessions/{stale['reading_session_id']}/segments", 200,
                       {"segment_id": segments[1].segment_id,
                        "candidate_errors": segments[1].candidate_errors})

            run = run_session(api, engine, child_id, segments)

        assert run.stale_sessions_closed == [stale["reading_session_id"]]
        assert run.session_id != stale["reading_session_id"]
        assert run.stored["status"] == "closed"
        assert len(run.stored["segments"]) == len(segments)
        with Session(engine) as db:
            old = db.get(ReadingSession, stale["reading_session_id"])
            assert old.status is ReadingSessionStatus.CLOSED and old.ended_at is not None
    finally:
        engine.dispose()
