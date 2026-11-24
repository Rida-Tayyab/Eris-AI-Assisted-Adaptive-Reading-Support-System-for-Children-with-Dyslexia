import os
from collections.abc import Iterator

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app.main import create_app
from tests.test_migrations import TEST_DATABASE_URL, _alembic_config, _reset


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


# --- Postgres fixtures for the adaptive-engine tests (SCRUM-129/130) ------------------------


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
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
            pytest.fail(message)  # never skip in CI (test_ci_guard.py)
        pytest.skip(message)
    yield eng
    eng.dispose()


@pytest.fixture
def db_engine(pg_engine: Engine) -> Iterator[Engine]:
    _reset(pg_engine)
    command.upgrade(_alembic_config(), "head")
    yield pg_engine
    _reset(pg_engine)


@pytest.fixture
def child_id(db_engine: Engine) -> int:
    with db_engine.begin() as conn:
        parent = conn.execute(text(
            "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email') "
            "RETURNING id"
        )).scalar_one()
        return conn.execute(text(
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Test Child', '2018-01-01', 2) RETURNING id"
        ), {"p": parent}).scalar_one()
