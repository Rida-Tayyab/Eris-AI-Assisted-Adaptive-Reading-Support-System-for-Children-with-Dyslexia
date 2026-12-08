"""EVAL-3: the adaptive-vs-fixed report from stored sessions (scripts/compare_study_arms.py).

The data is made through the reading-session API, so the script is read against rows shaped as
the app writes them."""
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine

from tests.reading_helpers import SKILLS, add_assessment
from tests.test_migrations import TEST_DATABASE_URL, _alembic_config, _reset

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "compare_study_arms", ROOT / "scripts" / "compare_study_arms.py"
)
cmp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = cmp  # dataclasses look their module up by name
_spec.loader.exec_module(cmp)

SOUND = {"type": "phonological_substitution", "reliability": "high"}
WEAK_SOUND = {"type": "phonological_substitution", "reliability": "low"}
OTHER_WORD = {"type": "word_substitution", "reliability": "low", "word_index": 0}


def new_child(db_engine: Engine, name: str) -> int:
    with db_engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES (:e, 'email') RETURNING id"
        ), {"e": f"{name}@example.com"}).scalar_one()
        child = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, :n, '2018-01-01', 2) RETURNING id"
        ), {"p": parent, "n": name}).scalar_one()
    add_assessment(db_engine, child, SKILLS)
    return child


def read(api: TestClient, child: int, arm: str, sentences: list[list[dict]]) -> None:
    """One closed session: each entry of `sentences` is the errors heard in one sentence."""
    started = api.post("/reading-sessions", json={"child_id": child, "policy": arm}).json()
    session, passage = started["reading_session_id"], started["passage_id"]
    for number, errors in enumerate(sentences, start=1):
        response = api.post(f"/reading-sessions/{session}/segments", json={
            "segment_id": f"{passage}-s{number:02d}", "candidate_errors": errors,
        })
        assert response.status_code == 200, response.text
    assert api.post(f"/reading-sessions/{session}/close").status_code == 200


def randomised(db_engine: Engine, *children: int) -> None:
    """The API stores an arm it was asked for as "forced"; make these stand for drawn ones."""
    with db_engine.begin() as conn:
        for child in children:
            conn.execute(text(
                "UPDATE children SET study_arm_source = 'random' WHERE id = :c"
            ), {"c": child})


def report(db_engine: Engine) -> str:
    with db_engine.connect() as conn:
        return cmp.build_report(conn, run_on=date(2026, 1, 1))


def part(full: str, title: str) -> str:
    return full.split(f"## {title}")[1].split("\n## ")[0]


def rows(section: str) -> list[str]:
    return [line for line in section.splitlines() if line.startswith("|")]


def test_the_three_measures_per_arm(api, db_engine):
    a, f, forced = (new_child(db_engine, n) for n in ("a", "f", "forced"))
    # adaptive: help after 1 recovers; the sound comes back in 4 (after help 1's window), which
    # brings more help, and 5 recovers from it.
    read(api, a, "adaptive", [[SOUND], [], [], [SOUND], []])
    read(api, a, "adaptive", [[OTHER_WORD]])  # next session: that sound is not heard
    # fixed: heard again straight away (not recovered), then quiet.
    read(api, f, "fixed", [[SOUND], [SOUND], []])
    read(api, forced, "adaptive", [[SOUND], [SOUND]])
    randomised(db_engine, a, f)

    full = report(db_engine)
    main = part(full, "Randomised children (the comparison)")
    assert "**Sample size: adaptive 1 child, fixed 1 child.**" in main
    assert "There is no comparison here" not in main
    assert "There is no comparison yet" not in full
    assert "(provisional definition, pending team sign-off)" in main
    table = rows(main)
    assert "| Children | 1 | 1 |" in table
    assert "| Reading sessions with a sentence read | 2 | 1 |" in table
    assert "| Sentences read | 6 | 3 |" in table
    assert "| Times help was shown | 2 | 2 |" in table
    assert "| Recovered / scored | 2/2 (100%) | 1/2 (50%) |" in table
    assert "| Later in the same session, after the window | 1/1 (100%) | 0/1 (0%) |" in table
    assert "| In the child's next session | 0/1 (0%) | no data |" in table
    first = next(line for line in table if line.startswith("| 1 |"))
    second = next(line for line in table if line.startswith("| 2 |"))
    assert "(100%)" in first.split("|")[2] and "(100%)" in first.split("|")[3]
    assert "(100%)" not in second.split("|")[2]  # one word was not heard as written
    assert second.split("|")[3].strip() == "no data"

    everyone = part(full, "All stored sessions (not a comparison)")
    assert "**Sample size: adaptive 2 children, fixed 1 child.**" in everyone
    assert "forced 1, random 2" in full


def test_an_empty_arm_is_said_not_scored_as_zero(api, db_engine):
    a = new_child(db_engine, "a")
    read(api, a, "adaptive", [[SOUND], [WEAK_SOUND], [], [WEAK_SOUND]])
    full = report(db_engine)
    # Said before any table, so it is seen by someone who only skims the top.
    assert "**There is no comparison yet.**" in full.split("\n## ")[0]
    main = part(full, "Randomised children (the comparison)")
    assert "**Sample size: adaptive 0 children, fixed 0 children.**" in main
    assert "no data in the adaptive or the fixed arm" in main
    assert "0%" not in main
    everyone = part(full, "All stored sessions (not a comparison)")
    assert "no data in the fixed arm" in everyone
    assert "| Not scored: unclear | 1 | 0 |" in rows(everyone)
    # Heard again later only weakly: neither "again" nor "not again".
    assert "| Left out as unclear | 1 | 0 |" in rows(everyone)
    assert "| Later in the same session, after the window | no data | no data |" in everyone


def test_it_claims_no_significance_and_names_nobody(api, db_engine):
    a = new_child(db_engine, "Zainab")
    read(api, a, "adaptive", [[SOUND], []])
    randomised(db_engine, a)
    full = report(db_engine)
    assert "**No significance test is run**" in full
    assert "significant" not in full.lower() and "p <" not in full and "p-value" not in full
    assert "Reading speed: **no data**" in full  # sent without a recording
    assert "Zainab" not in full


def test_reading_speed_per_arm(api, db_engine):
    a, f = new_child(db_engine, "a"), new_child(db_engine, "f")
    read(api, a, "adaptive", [[], [{"type": "omission", "reliability": "high", "word_index": 0}]])
    read(api, f, "fixed", [[], []])
    randomised(db_engine, a, f)
    with db_engine.begin() as conn:
        # 2 s of speech in a 6 s recording for each of the adaptive child's sentences; the fixed
        # child's second sentence has no word timings.
        conn.execute(text("UPDATE reading_segments SET speech_ms = 2000, recording_ms = 6000"))
        conn.execute(text(
            "UPDATE reading_segments SET speech_ms = NULL FROM reading_sessions s "
            "WHERE s.id = reading_session_id AND s.child_id = :c AND position = 1"
        ), {"c": f})
        passage = conn.execute(text("SELECT passage_id FROM reading_sessions LIMIT 1")).scalar_one()
    counts = cmp.sentence_word_counts(passage)
    first, second = counts[f"{passage}-s01"], counts[f"{passage}-s02"]

    main = part(report(db_engine), "Randomised children (the comparison)")
    heard = next(r for r in rows(main) if r.startswith("| 1: first to last word heard |"))
    whole = next(r for r in rows(main) if r.startswith("| 1: over the whole recording |"))
    # The omitted word is not counted as read. Fixed: only the sentence with a speech time.
    assert f"({first + second - 1} words)" in heard.split("|")[2]
    assert f"{60000 * (first + second - 1) / 4000:.0f} (" in heard.split("|")[2]
    assert f"{60000 * first / 2000:.0f} ({first} words)" in heard.split("|")[3]
    assert f"{60000 * (first + second) / 12000:.0f} ({first + second} words)" in whole.split("|")[3]


def test_it_reads_a_database_from_before_study_arms(pg_engine):
    _reset(pg_engine)
    command.upgrade(_alembic_config(), "0007")
    try:
        with pg_engine.begin() as conn:
            parent = conn.execute(text(
                "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email') "
                "RETURNING id"
            )).scalar_one()
            child = conn.execute(text(
                "INSERT INTO children (parent_id, display_name, birth_date, grade) "
                "VALUES (:p, 'c', '2018-01-01', 2) RETURNING id"
            ), {"p": parent}).scalar_one()
            for settings in ({}, {"policy": "fixed"}):  # no policy stored: before EVAL-1
                session = conn.execute(text(
                    "INSERT INTO reading_sessions (child_id, config_version, status, "
                    "controller_state_json) VALUES (:c, '1', 'closed', CAST(:j AS jsonb)) "
                    "RETURNING id"
                ), {"c": child, "j": json.dumps({"settings": settings})}).scalar_one()
                conn.execute(text(
                    "INSERT INTO reading_segments (reading_session_id, segment_id, position, "
                    "candidate_errors_json, interventions_json) "
                    "VALUES (:s, 'x', 0, CAST('[]' AS jsonb), CAST('[]' AS jsonb))"
                ), {"s": session})
        full = report(pg_engine)
    finally:
        _reset(pg_engine)
    assert "**no child was randomised**" in full
    everyone = part(full, "All stored sessions (not a comparison)")
    assert "adaptive 1 child, fixed 1 child." in everyone
    assert "adaptive 0 children, fixed 0 children." in part(
        full, "Randomised children (the comparison)")


def test_the_command_prints_and_saves_the_report(api, db_engine, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    out = tmp_path / "report.md"
    cmp.main(["--out", str(out)])
    saved = out.read_text(encoding="utf-8")
    assert saved.startswith("# Adaptive vs. fixed")
    assert saved in capsys.readouterr().out
