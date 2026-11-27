"""Tests for the seed loader (D1-4). Most need the Postgres test database, like the migration tests.

Run `docker compose up -d db` first. If Postgres cannot be reached those tests are skipped, so
run `pytest -q -rs` to see skips (with CI=true, as in GitHub Actions, they fail instead).
The test database is emptied before and after each test.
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
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError
from sqlalchemy.pool import NullPool

from app.seed import loader
from app.seed.loader import ContentInUseError, load_seed
from app.seed.validate import load_seed_data

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris_test"
)
TABLES = ("items", "passages", "comprehension_questions")


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL.replace("%", "%%"))
    return cfg


def _reset(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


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
        message = (
            "Postgres test database not reachable. Is `docker compose up -d db` running, "
            "and does the eris_test database exist?"
        )
        if os.environ.get("CI"):
            pytest.fail(message)  # in CI a missing database must fail the run, never skip
        pytest.skip(message)
    yield eng
    eng.dispose()


@pytest.fixture
def bare_db(engine: Engine) -> Iterator[Engine]:
    """An empty test database with no tables at all."""
    _reset(engine)
    yield engine
    _reset(engine)


@pytest.fixture
def db(bare_db: Engine) -> Engine:
    """An empty test database with all migrations applied."""
    command.upgrade(_alembic_config(), "head")
    return bare_db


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


def _active(engine: Engine, table: str, key: str) -> bool:
    with engine.connect() as conn:
        return conn.execute(
            text(f"SELECT active FROM {table} WHERE seed_key = :k"), {"k": key}
        ).scalar_one()


def _record_response(engine: Engine, item_key: str) -> int:
    """Have a child answer one item. Returns the item's id."""
    with engine.begin() as conn:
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
        item = conn.execute(
            text("SELECT id FROM items WHERE seed_key = :k"), {"k": item_key}
        ).scalar_one()
        conn.execute(text(
            "INSERT INTO item_responses (stage_run_id, item_id, status, correct) "
            "VALUES (:r, :i, 'scored', true)"), {"r": run, "i": item})
    return item


def _item(items: list[dict], key: str) -> dict:
    return next(i for i in items if i["seed_key"] == key)


# --- Loading and idempotency -----------------------------------------------------------------


def test_first_load_adds_every_row(db, seed):
    items, passages = seed
    questions = sum(len(p["questions"]) for p in passages)
    result = load_seed(db, items, passages)
    assert result["items"] == {"added": len(items), "already_there": 0, "retired": 0}
    assert result["passages"] == {"added": len(passages), "already_there": 0, "retired": 0}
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
    assert second["items"]["retired"] == 0 and second["passages"]["retired"] == 0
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
    assert _record_response(db, "1A_01") > 0


def test_an_empty_seed_is_refused(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    with pytest.raises(ValueError):
        load_seed(db, [], passages)
    assert _active(db, "items", "1A_01") is True


# --- Removed content is retired, never deleted ------------------------------------------------


def test_item_missing_from_the_seed_is_retired_and_returns_when_added_back(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    removed = _item(items, "1D_03")

    result = load_seed(db, [i for i in items if i is not removed], passages)

    assert result["items"]["retired"] == 1
    assert _active(db, "items", "1D_03") is False  # kept, so its history stays
    assert _counts(db)["items"] == len(items)

    again = load_seed(db, items, passages)  # the key is back in the seed
    assert again["items"]["retired"] == 0
    assert _active(db, "items", "1D_03") is True
    assert _counts(db)["items"] == len(items)


def test_passage_missing_from_the_seed_is_retired(db, seed):
    items, passages = seed
    load_seed(db, items, passages)

    result = load_seed(db, items, [p for p in passages if p["seed_key"] != "P2C"])

    assert result["passages"]["retired"] == 1
    assert _active(db, "passages", "P2C") is False
    assert _active(db, "passages", "P2B") is True


def test_an_answered_item_can_be_retired_and_keeps_its_history(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    item_id = _record_response(db, "1D_03")

    load_seed(db, [i for i in items if i["seed_key"] != "1D_03"], passages)

    assert _active(db, "items", "1D_03") is False
    with db.connect() as conn:
        assert conn.execute(
            text("SELECT count(*) FROM item_responses WHERE item_id = :i"), {"i": item_id}
        ).scalar_one() == 1


# --- Who owns `active`: the seed files -------------------------------------------------------


def test_manual_deactivation_is_overwritten_by_the_seed(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    with db.begin() as conn:
        conn.execute(text("UPDATE items SET active = false WHERE seed_key = '1D_02'"))
        conn.execute(text("UPDATE passages SET active = false WHERE seed_key = 'P1A'"))

    load_seed(db, items, passages)

    assert _active(db, "items", "1D_02") is True
    assert _active(db, "passages", "P1A") is True


def test_the_seed_file_can_switch_content_off(db, seed):
    items, passages = seed
    _item(items, "1D_02")["active"] = False
    passages[0]["active"] = False
    load_seed(db, items, passages)
    assert _active(db, "items", "1D_02") is False
    assert _active(db, "passages", passages[0]["seed_key"]) is False
    assert _active(db, "items", "1D_01") is True


# --- Answered items are frozen ---------------------------------------------------------------


def test_an_answered_item_cannot_change_meaning(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    _record_response(db, "1D_01")

    _item(items, "1D_01")["prompt_json"]["word"] = "sun"
    _item(items, "1D_01")["expected_json"] = {"answer": "sun", "accepted_variants": ["sun"]}
    _item(items, "1D_02")["prompt_json"]["instruction"] = "Changed, but nobody answered 1D_02."

    with pytest.raises(ContentInUseError) as caught:
        load_seed(db, items, passages)

    assert caught.value.keys == ["1D_01"]
    with db.connect() as conn:  # nothing at all was written, not even the unanswered change
        word = conn.execute(
            text("SELECT prompt_json ->> 'word' FROM items WHERE seed_key = '1D_01'")
        ).scalar_one()
        instruction = conn.execute(
            text("SELECT prompt_json ->> 'instruction' FROM items WHERE seed_key = '1D_02'")
        ).scalar_one()
    assert word == "hot"
    assert instruction == "Read this word out loud."


def test_an_answered_item_may_change_pool_or_active_but_not_meaning(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    item_id = _record_response(db, "1D_04")

    _item(items, "1D_04")["pool"] = "core"
    _item(items, "1D_04")["active"] = False
    load_seed(db, items, passages)

    assert _ids(db, "items")["1D_04"] == item_id
    assert _active(db, "items", "1D_04") is False


def test_a_new_seed_key_replaces_an_answered_item_safely(db, seed):
    items, passages = seed
    load_seed(db, items, passages)
    old_id = _record_response(db, "1D_01")

    replacement = copy.deepcopy(_item(items, "1D_01"))
    replacement["seed_key"] = "1D_01b"
    replacement["prompt_json"]["word"] = "sun"
    replacement["expected_json"] = {"answer": "sun", "accepted_variants": ["sun"]}
    new_items = [i for i in items if i["seed_key"] != "1D_01"] + [replacement]
    load_seed(db, new_items, passages)

    assert _active(db, "items", "1D_01") is False
    assert _active(db, "items", "1D_01b") is True
    assert _ids(db, "items")["1D_01"] == old_id
    with db.connect() as conn:
        assert conn.execute(
            text("SELECT prompt_json ->> 'word' FROM items WHERE id = :i"), {"i": old_id}
        ).scalar_one() == "hot"  # the answered item still means what it meant


# --- Rows that existed before the seed keys (migration 0002) ---------------------------------


def test_rows_from_before_the_migration_stay_inactive_next_to_the_seed(bare_db, seed):
    items, passages = seed
    cfg = _alembic_config()
    command.upgrade(cfg, "0001")
    with bare_db.begin() as conn:
        conn.execute(text(
            "INSERT INTO items (stage_no, task_code, prompt_json, expected_json) "
            "VALUES (1, '1D', CAST('{}' AS jsonb), CAST('{}' AS jsonb))"))
        conn.execute(text(
            "INSERT INTO passages (level, title, text, word_count) VALUES (1, 'Old', 'Old.', 1)"))
    command.upgrade(cfg, "head")

    load_seed(bare_db, items, passages)

    with bare_db.connect() as conn:
        legacy = conn.execute(text(
            "SELECT seed_key, pool, active FROM items WHERE seed_key LIKE 'legacy-%'")).all()
        active_items = conn.execute(text("SELECT count(*) FROM items WHERE active")).scalar_one()
        active_passages = conn.execute(
            text("SELECT count(*) FROM passages WHERE active")).scalar_one()
    assert [(pool, active) for _, pool, active in legacy] == [("unassigned", False)]
    assert active_items == len(items)  # the engine sees each seeded item exactly once
    assert active_passages == len(passages)


# --- The command line ------------------------------------------------------------------------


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
    assert second.stdout.count(" 0 retired") == 2
    assert _counts(db) == counts


def test_command_line_hints_at_the_migration_when_there_are_no_tables(bare_db):
    result = _run_seed_cli()
    assert result.returncode == 1
    assert "alembic upgrade head" in result.stdout


def test_command_line_hints_at_the_migration_when_the_schema_is_old(bare_db):
    command.upgrade(_alembic_config(), "0001")  # items exists, but without seed_key
    result = _run_seed_cli()
    assert result.returncode == 1
    assert "alembic upgrade head" in result.stdout


def test_command_line_reports_answered_items_that_would_change(db, seed, monkeypatch):
    items, passages = seed
    load_seed(db, items, passages)
    _record_response(db, "1D_01")
    _item(items, "1D_01")["prompt_json"]["word"] = "sun"
    _item(items, "1D_01")["expected_json"]["answer"] = "sun"
    monkeypatch.setattr(loader, "load_seed_data", lambda: (items, passages))
    monkeypatch.setattr(loader, "get_engine", lambda: db)

    assert loader.main() == 1


# --- Error handling: only schema errors get the migration hint -------------------------------


class _FakeDbError(Exception):
    def __init__(self, message: str, sqlstate: str | None = None):
        super().__init__(message)
        self.sqlstate = sqlstate


def _fail_with(error: Exception, monkeypatch):
    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(loader, "load_seed", boom)


@pytest.mark.parametrize("sqlstate", ["42P01", "42703"])
def test_missing_table_or_column_gets_the_migration_hint(sqlstate, monkeypatch, capsys):
    _fail_with(ProgrammingError("INSERT ...", {}, _FakeDbError("relation is missing", sqlstate)),
               monkeypatch)
    assert loader.main() == 1
    assert "alembic upgrade head" in capsys.readouterr().out


def test_other_programming_errors_are_not_shown_as_a_migration_hint(monkeypatch, capsys):
    _fail_with(ProgrammingError("INSERT ...", {}, _FakeDbError("syntax error", "42601")),
               monkeypatch)
    with pytest.raises(ProgrammingError):
        loader.main()
    assert "alembic upgrade head" not in capsys.readouterr().out


def test_connection_problems_show_the_real_database_message(monkeypatch, capsys):
    _fail_with(OperationalError("connect", {}, _FakeDbError("password authentication failed")),
               monkeypatch)
    assert loader.main() == 1
    out = capsys.readouterr().out
    assert "password authentication failed" in out
    assert "alembic upgrade head" not in out
