"""Tests for the seed loader (D1-4). They need the Postgres test database, like the migration tests.

Run `docker compose up -d db` first. If Postgres cannot be reached the tests are skipped, so run
`pytest -q -rs` to see skips. The test database is emptied before and after each test.
"""
import copy
import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.pool import NullPool

from app.seed.loader import load_seed
from app.seed.validate import load_seed_data

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris_test"
)
TABLES = ("items", "passages", "comprehension_questions")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    url = make_url(TEST_DATABASE_URL)
    if "test" not in (url.database or ""):
        pytest.fail(f"Refusing to wipe database {url.database!r}: its name must contain 'test'.")
    eng = create_engine(url, poolclass=NullPool)
    try:
        with eng.connect():
            pass
    except OperationalError:
        eng.dispose()
        pytest.skip(
            "Postgres test database not reachable. Is `docker compose up -d db` running, "
            "and does the eris_test database exist?"
        )
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Engine]:
    """An empty test database with all migrations applied."""
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL.replace("%", "%%"))
    command.upgrade(cfg, "head")
    yield engine
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


@pytest.fixture
def seed():
    items, passages = load_seed_data()
    return copy.deepcopy(items), copy.deepcopy(passages)


def _counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES}


def _ids(engine: Engine, table: str) -> dict[str, int]:
    with engine.connect() as conn:
        return dict(conn.execute(text(f"SELECT seed_key, id FROM {table}")).all())


def test_first_load_adds_every_row(db, seed):
    items, passages = seed
    questions = sum(len(p["questions"]) for p in passages)
    result = load_seed(db, items, passages)
    assert result["items"] == {"added": len(items), "already_there": 0}
    assert result["passages"] == {"added": len(passages), "already_there": 0}
    assert result["questions"] == {"added": questions, "already_there": 0}
    assert _counts(db) == {
        "items": len(items), "passages": len(passages), "comprehension_questions": questions,
    }


def test_loading_twice_creates_no_duplicates(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    before_counts = _counts(db)
    before_ids = {t: _ids(db, t) for t in TABLES}

    second = load_seed(db, items, passages)

    assert all(part["added"] == 0 for part in second.values())
    assert _counts(db) == before_counts
    assert {t: _ids(db, t) for t in TABLES} == before_ids  # same rows, same ids


def test_changed_content_is_refreshed_in_place(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    ids = _ids(db, "items")

    items[0]["prompt_json"]["instruction"] = "A new instruction."
    passages[0]["questions"][0]["question"] = "A new question?"
    load_seed(db, items, passages)

    assert _ids(db, "items") == ids
    with db.connect() as conn:
        instruction = conn.execute(
            text("SELECT prompt_json ->> 'instruction' FROM items WHERE seed_key = :k"),
            {"k": items[0]["seed_key"]},
        ).scalar_one()
        question = conn.execute(
            text("SELECT question FROM comprehension_questions WHERE seed_key = :k"),
            {"k": passages[0]["questions"][0]["seed_key"]},
        ).scalar_one()
    assert instruction == "A new instruction."
    assert question == "A new question?"
    assert sum(_counts(db).values()) == len(items) + len(passages) + 4 * len(passages)


def test_every_question_points_at_its_own_passage(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    with db.connect() as conn:
        rows = conn.execute(text(
            "SELECT p.seed_key, q.seed_key, q.correct_option, q.options_json "
            "FROM comprehension_questions q JOIN passages p ON p.id = q.passage_id"
        )).all()
    expected = {q["seed_key"]: p["seed_key"] for p in passages for q in p["questions"]}
    assert {question: passage for passage, question, _, _ in rows} == expected
    for _, question, correct, options in rows:
        assert [o["id"] for o in options].count(correct) == 1, question


def test_seed_keys_must_be_unique_in_the_database(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.execute(text(
            "INSERT INTO items (seed_key, stage_no, task_code, pool, prompt_json, expected_json) "
            "VALUES ('1A_01', 1, '1A', 'core', CAST('{}' AS jsonb), CAST('{}' AS jsonb))"
        ))


def test_seeded_items_work_with_the_response_tables(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    with db.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES ('a@example.com', 'email') "
            "RETURNING id")).scalar_one()
        child = conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Test', '2018-01-01', 2) RETURNING id"), {"p": parent}).scalar_one()
        session = conn.execute(text(
            "INSERT INTO assessment_sessions (child_id, config_version) VALUES (:c, '1.1.0') "
            "RETURNING id"), {"c": child}).scalar_one()
        run = conn.execute(text(
            "INSERT INTO stage_runs (session_id, stage_no) VALUES (:s, 1) RETURNING id"),
            {"s": session}).scalar_one()
        item = conn.execute(text("SELECT id FROM items WHERE seed_key = '1A_01'")).scalar_one()
        conn.execute(text(
            "INSERT INTO item_responses (stage_run_id, item_id, status, correct) "
            "VALUES (:r, :i, 'scored', true)"), {"r": run, "i": item})


def _run_seed_cli() -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": TEST_DATABASE_URL}
    return subprocess.run(
        [sys.executable, "-m", "app.seed"], cwd=BACKEND_DIR, env=env,
        capture_output=True, text=True, timeout=120,
    )


def test_command_line_loader_is_idempotent(db, seed):
    items, passages = seed
    first = _run_seed_cli()
    assert first.returncode == 0, first.stdout + first.stderr
    assert f"{len(items)} added" in first.stdout
    counts = _counts(db)
    assert counts["items"] == len(items)

    second = _run_seed_cli()
    assert second.returncode == 0, second.stdout + second.stderr
    assert second.stdout.count(" 0 added") == 3
    assert _counts(db) == counts
