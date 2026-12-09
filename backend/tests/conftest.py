import os
from collections.abc import Iterator

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.session import get_db
from app.main import create_app
from tests.test_migrations import TEST_DATABASE_URL, _alembic_config, _reset

# No background eSpeak NG lookups at app startup during the tests (SCRUM-186): they would run
# alongside tests that stand in for eSpeak NG. Tests that want the warm-up set it themselves.
os.environ["ERIS_WARM_PHONES"] = "0"

# Reading-session tests are about the adaptive loop: give their children that arm instead of a
# random one (EVAL-2). test_study_arms.py removes this to test random assignment itself.
os.environ["ERIS_FORCE_ARM"] = "adaptive"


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


@pytest.fixture
def api(db_engine: Engine) -> Iterator[TestClient]:
    """The app, with each request using a session on the test database."""
    def test_db() -> Iterator[Session]:
        with Session(db_engine, expire_on_commit=False) as db:
            yield db

    app = create_app()
    app.dependency_overrides[get_db] = test_db
    with TestClient(app) as client:
        yield client


# --- the dev/debug tool's own database (SCRUM-133/147) -----------------------------------


@pytest.fixture
def demo_url(pg_engine: Engine) -> Iterator[str]:
    """eris_test_demo on the test server: the dev/debug tool wipes its database, so it gets its own.
    Created by the tool itself, dropped afterwards."""
    url = make_url(TEST_DATABASE_URL).set(database="eris_test_demo")
    yield url.render_as_string(hide_password=False)
    admin = create_engine(url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text('DROP DATABASE IF EXISTS "eris_test_demo" WITH (FORCE)'))
    admin.dispose()
