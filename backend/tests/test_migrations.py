"""Migration tests for the assessment schema (D1-3).

They run the real Alembic migration on a Postgres database whose name contains "test"
(docker compose creates `eris_test`; override with TEST_DATABASE_URL). Start it with
`docker compose up -d db`. If Postgres cannot be reached the tests are skipped, so run
`pytest -q -rs` to see skips. With CI=true (as in GitHub Actions) they fail instead.
The test database is emptied before and after each test.
"""
import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.enums import ErrorType, EvidenceLevel, ResponseStatus, StageOutcome
from app.db.models import ASR_JSON_REQUIRED_KEYS, Base
from app.interventions.sessions import start_reading_session

BACKEND_DIR = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris_test"
)

EXPECTED_TABLES = {
    "parents", "children",
    "assessment_sessions", "stage_runs",
    "items", "passages", "comprehension_questions",
    "item_responses", "reading_events",
    "skill_profile_snapshots", "error_profile_snapshots", "learner_profiles",
    # Adaptive reading sessions (SCRUM-129, migration 0003; SCRUM-131, migration 0004).
    "reading_sessions", "learner_intervention_states", "effectiveness_cells",
    "intervention_records", "reading_segments",
}

# Key columns named in the D1-3 ticket and docs/assessment-plan.md section 3.
EXPECTED_COLUMNS = {
    "parents": {"id", "email", "auth_provider", "created_at"},
    "children": {"id", "parent_id", "display_name", "birth_date", "grade", "consent_audio",
                 "created_at", "study_arm", "study_arm_source", "study_arm_assigned_at"},
    "assessment_sessions": {"id", "child_id", "started_at", "ended_at", "status",
                            "config_version", "final_reading_profile", "comprehension_status",
                            "decoding_level", "passage_level"},
    "stage_runs": {"id", "session_id", "stage_no", "started_at", "ended_at", "outcome",
                   "score_json", "duration_ms"},
    "items": {"id", "seed_key", "stage_no", "task_code", "pool", "level", "prompt_json",
              "expected_json", "active"},
    "passages": {"id", "seed_key", "level", "title", "text", "word_count", "active"},
    "comprehension_questions": {"id", "seed_key", "passage_id", "type", "question",
                                "options_json", "correct_option"},
    "item_responses": {"id", "stage_run_id", "item_id", "status", "correct", "response_time_ms",
                       "attempt_no", "asr_json", "events_json", "created_at"},
    "reading_events": {"id", "stage_run_id", "word_index", "expected", "recognized",
                       "error_type", "confidence", "t_start", "t_end"},
    "skill_profile_snapshots": {"id", "session_id", "child_id", "scores_json",
                                "confidence_json", "created_at"},
    "error_profile_snapshots": {"id", "session_id", "child_id", "counts_json",
                                "evidence_level", "created_at"},
    "learner_profiles": {"child_id", "reading_profile", "decoding_level", "passage_level",
                         "updated_at"},
    # SCRUM-129 (migration 0003) and SCRUM-131 (migration 0004).
    "reading_sessions": {"id", "child_id", "started_at", "ended_at", "status",
                         "config_version", "controller_state_json", "passage_id", "policy"},
    "learner_intervention_states": {"child_id", "skill_profile_json", "error_profile_json",
                                    "updated_at"},
    "effectiveness_cells": {"id", "child_id", "error_type", "intervention_id", "q_value",
                            "updated_at"},
    "intervention_records": {"id", "child_id", "reading_session_id", "position",
                             "error_type", "intervention_id", "reward", "outcome",
                             "created_at"},
    "reading_segments": {"id", "reading_session_id", "segment_id", "position",
                         "candidate_errors_json", "interventions_json", "recording_ms",
                         "speech_ms", "words_recognised", "created_at"},
}

EXPECTED_INDEXES = {
    "ix_item_responses_stage_run_id": ("item_responses", ["stage_run_id"]),
    "ix_reading_events_stage_run_id_error_type": ("reading_events",
                                                  ["stage_run_id", "error_type"]),
    "ix_assessment_sessions_child_id_started_at": ("assessment_sessions",
                                                   ["child_id", "started_at"]),
    "ix_reading_sessions_child_id_started_at": ("reading_sessions",
                                                ["child_id", "started_at"]),
}

ASR_OK = '{"asr_model": "test-model", "pipeline_version": "0.0.1", "words": []}'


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


def _reset(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))


def _alembic_config() -> Config:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL.replace("%", "%%"))
    return cfg


@pytest.fixture
def empty_db(engine: Engine) -> Iterator[Engine]:
    _reset(engine)
    yield engine
    _reset(engine)


@pytest.fixture
def migrated(empty_db: Engine) -> Engine:
    command.upgrade(_alembic_config(), "head")
    return empty_db


def _tables(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_upgrade_creates_all_tables_on_a_fresh_database(migrated: Engine):
    assert _tables(migrated) == EXPECTED_TABLES


def test_key_columns_exist(migrated: Engine):
    insp = inspect(migrated)
    for table, expected in EXPECTED_COLUMNS.items():
        actual = {col["name"] for col in insp.get_columns(table)}
        assert expected <= actual, f"{table} is missing {expected - actual}"


def test_required_indexes_exist(migrated: Engine):
    insp = inspect(migrated)
    for name, (table, columns) in EXPECTED_INDEXES.items():
        found = {ix["name"]: ix["column_names"] for ix in insp.get_indexes(table)}
        assert found.get(name) == columns, f"{table}: expected index {name} on {columns}"


def test_no_column_holds_raw_audio(migrated: Engine):
    insp = inspect(migrated)
    audio_columns = set()
    for table in EXPECTED_TABLES:
        for col in insp.get_columns(table):
            assert "BYTEA" not in str(col["type"]).upper(), f"{table}.{col['name']} is binary"
            if "audio" in col["name"].lower():
                audio_columns.add((table, col["name"]))
    assert audio_columns == {("children", "consent_audio")}


def test_models_match_the_migration(migrated: Engine):
    with migrated.connect() as conn:
        ctx = MigrationContext.configure(conn, opts={"compare_type": True})
        assert compare_metadata(ctx, Base.metadata) == []


def _insert(conn, sql: str, **params) -> int:
    return conn.execute(text(sql + " RETURNING id"), params).scalar_one()


@pytest.fixture
def chain(migrated: Engine) -> dict[str, int]:
    """One parent -> child -> session -> stage run, plus one item."""
    with migrated.begin() as conn:
        parent = _insert(
            conn, "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email')"
        )
        child = _insert(
            conn,
            "INSERT INTO children (parent_id, display_name, birth_date, grade) "
            "VALUES (:p, 'Test Child', '2018-01-01', 2)",
            p=parent,
        )
        session = _insert(
            conn, "INSERT INTO assessment_sessions (child_id, config_version) VALUES (:c, '1.1.0')",
            c=child,
        )
        stage_run = _insert(
            conn, "INSERT INTO stage_runs (session_id, stage_no) VALUES (:s, 1)", s=session
        )
        item = _insert(
            conn,
            "INSERT INTO items (seed_key, stage_no, task_code, pool, level, prompt_json, "
            "expected_json) "
            "VALUES ('T_01', 1, '1A', 'core', 1, CAST('{}' AS jsonb), CAST('{}' AS jsonb))",
            )
    return {"parent": parent, "child": child, "session": session, "stage_run": stage_run,
            "item": item}


def test_column_defaults(migrated: Engine, chain: dict[str, int]):
    with migrated.connect() as conn:
        child = conn.execute(
            text("SELECT consent_audio, created_at FROM children WHERE id = :i"),
            {"i": chain["child"]},
        ).one()
        session = conn.execute(
            text("SELECT status, started_at FROM assessment_sessions WHERE id = :i"),
            {"i": chain["session"]},
        ).one()
        item_active = conn.execute(
            text("SELECT active FROM items WHERE id = :i"), {"i": chain["item"]}
        ).scalar_one()
    assert child.consent_audio is False and child.created_at is not None
    assert session.status == "in_progress" and session.started_at is not None
    assert item_active is True


@pytest.mark.parametrize("status", [m.value for m in ResponseStatus])
def test_every_response_status_can_be_stored(migrated, chain, status):
    with migrated.begin() as conn:
        _insert(
            conn,
            "INSERT INTO item_responses (stage_run_id, item_id, status) VALUES (:r, :i, :s)",
            r=chain["stage_run"], i=chain["item"], s=status,
        )


def test_attempt_number_defaults_to_one(migrated, chain):
    with migrated.begin() as conn:
        rid = _insert(
            conn,
            "INSERT INTO item_responses (stage_run_id, item_id, status) "
            "VALUES (:r, :i, 'scored')",
            r=chain["stage_run"], i=chain["item"],
        )
        attempt = conn.execute(
            text("SELECT attempt_no FROM item_responses WHERE id = :i"), {"i": rid}
        ).scalar_one()
    assert attempt == 1


@pytest.mark.parametrize("outcome", [m.value for m in StageOutcome])
def test_every_stage_outcome_can_be_stored(migrated, chain, outcome):
    with migrated.begin() as conn:
        conn.execute(
            text("UPDATE stage_runs SET outcome = :o WHERE id = :i"),
            {"o": outcome, "i": chain["stage_run"]},
        )


@pytest.mark.parametrize("error_type", [m.value for m in ErrorType])
def test_every_error_type_can_be_stored(migrated, chain, error_type):
    with migrated.begin() as conn:
        _insert(
            conn,
            "INSERT INTO reading_events (stage_run_id, error_type) VALUES (:r, :e)",
            r=chain["stage_run"], e=error_type,
        )


@pytest.mark.parametrize("level", [m.value for m in EvidenceLevel])
def test_every_evidence_level_can_be_stored(migrated, chain, level):
    with migrated.begin() as conn:
        _insert(
            conn,
            "INSERT INTO error_profile_snapshots (session_id, child_id, counts_json, "
            "evidence_level) VALUES (:s, :c, CAST('{}' AS jsonb), :l)",
            s=chain["session"], c=chain["child"], l=level,
        )


def test_values_outside_the_enums_are_rejected(migrated, chain):
    bad_statements = [
        ("INSERT INTO item_responses (stage_run_id, item_id, status) VALUES (:r, :i, 'wrong')",
         {"r": chain["stage_run"], "i": chain["item"]}),
        ("UPDATE stage_runs SET outcome = 'maybe' WHERE id = :r", {"r": chain["stage_run"]}),
        ("INSERT INTO reading_events (stage_run_id, error_type) VALUES (:r, 'typo')",
         {"r": chain["stage_run"]}),
        ("INSERT INTO error_profile_snapshots (session_id, child_id, counts_json, "
         "evidence_level) VALUES (:s, :c, CAST('{}' AS jsonb), 'bogus')",
         {"s": chain["session"], "c": chain["child"]}),
    ]
    for sql, params in bad_statements:
        with pytest.raises(IntegrityError), migrated.begin() as conn:
            conn.execute(text(sql), params)


def test_asr_json_must_name_model_and_pipeline_version(migrated, chain):
    insert = (
        "INSERT INTO item_responses (stage_run_id, item_id, status, asr_json) "
        "VALUES (:r, :i, 'scored', CAST(:a AS jsonb))"
    )
    base = {"r": chain["stage_run"], "i": chain["item"]}
    with migrated.begin() as conn:  # complete provenance is accepted
        conn.execute(text(insert), {**base, "a": ASR_OK})
    for key in ASR_JSON_REQUIRED_KEYS:  # each key is required
        incomplete = json.dumps({k: "x" for k in ASR_JSON_REQUIRED_KEYS if k != key})
        with pytest.raises(IntegrityError), migrated.begin() as conn:
            conn.execute(text(insert), {**base, "a": incomplete})


def test_deleting_a_parent_removes_the_childs_data(migrated, chain):
    with migrated.begin() as conn:
        _insert(
            conn,
            "INSERT INTO item_responses (stage_run_id, item_id, status) VALUES (:r, :i, 'scored')",
            r=chain["stage_run"], i=chain["item"],
        )
        conn.execute(text("DELETE FROM parents WHERE id = :p"), {"p": chain["parent"]})
        for table in ("children", "assessment_sessions", "stage_runs", "item_responses"):
            assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0


def test_downgrade_returns_to_an_empty_schema_and_upgrade_works_again(migrated: Engine):
    cfg = _alembic_config()
    command.downgrade(cfg, "base")
    assert _tables(migrated) == set()
    command.upgrade(cfg, "head")
    assert _tables(migrated) == EXPECTED_TABLES


def test_upgrade_points_learner_profiles_at_the_latest_snapshot(empty_db: Engine):
    """Children assessed before 0005 keep a way to their skill snapshot (last_session_id), so
    they can still start reading sessions after the upgrade."""
    cfg = _alembic_config()
    command.upgrade(cfg, "0004")
    with empty_db.begin() as conn:
        parent = _insert(conn, "INSERT INTO parents (email, auth_provider) "
                               "VALUES ('old@example.com', 'email')")

        def child(name: str) -> int:
            return _insert(conn, "INSERT INTO children (parent_id, display_name, birth_date, "
                                 "grade) VALUES (:p, :n, '2018-01-01', 2)",
                           p=parent, n=name)

        def snapshot(child_id: int) -> int:
            session = _insert(conn, "INSERT INTO assessment_sessions (child_id, config_version, "
                                    "status) VALUES (:c, '1.0.0', 'finished')",
                              c=child_id)
            _insert(conn, "INSERT INTO skill_profile_snapshots (session_id, child_id, "
                          "scores_json, confidence_json) VALUES (:s, :c, "
                          "CAST('{\"blending\": {\"score\": 0.8}}' AS jsonb), "
                          "CAST('{}' AS jsonb))", s=session, c=child_id)
            return session

        no_profile, with_profile, never = child("A"), child("B"), child("C")
        snapshot(no_profile)
        latest = snapshot(no_profile)
        with_profile_session = snapshot(with_profile)
        conn.execute(text("INSERT INTO learner_profiles (child_id, reading_profile) "
                          "VALUES (:c, 'developing_reader')"), {"c": with_profile})

    command.upgrade(cfg, "head")
    with empty_db.connect() as conn:
        rows = dict(conn.execute(text(
            "SELECT child_id, last_session_id FROM learner_profiles")).all())
        kept = conn.execute(text("SELECT reading_profile FROM learner_profiles "
                                 "WHERE child_id = :c"), {"c": with_profile}).scalar_one()
    assert rows == {no_profile: latest, with_profile: with_profile_session}
    assert never not in rows
    assert kept == "developing_reader"

    with Session(empty_db) as db, db.begin():
        assert start_reading_session(db, no_profile).learner_state_source == "assessment"


def test_upgrade_records_the_arm_of_children_already_reading(empty_db: Engine):
    """EVAL-2 (0008): existing sessions get the policy they stored (none stored means adaptive),
    and a child who was already reading keeps their first one, marked as never randomised."""
    cfg = _alembic_config()
    command.upgrade(cfg, "0007")
    with empty_db.begin() as conn:
        parent = _insert(
            conn, "INSERT INTO parents (email, auth_provider) VALUES ('p@example.com', 'email')"
        )
        children = [
            _insert(
                conn,
                "INSERT INTO children (parent_id, display_name, birth_date, grade) "
                "VALUES (:p, 'Test Child', '2018-01-01', 2)",
                p=parent,
            )
            for _ in range(3)
        ]
        old, fixed_first, never_read = children
        for child, day, settings in (
            (old, 1, "{}"),                          # from before EVAL-1: no policy stored
            (fixed_first, 1, '{"policy": "fixed"}'),
            (fixed_first, 2, '{"policy": "adaptive"}'),
        ):
            _insert(
                conn,
                "INSERT INTO reading_sessions (child_id, config_version, status, started_at, "
                "controller_state_json) VALUES (:c, '1.1.0', 'closed', :at, "
                "CAST(:state AS jsonb))",
                c=child, at=f"2026-12-0{day} 10:00:00+00",
                state=f'{{"settings": {settings}, "state": {{}}}}',
            )

    command.upgrade(cfg, "head")

    with empty_db.connect() as conn:
        policies = conn.execute(text(
            "SELECT child_id, policy FROM reading_sessions ORDER BY child_id, started_at"
        )).all()
        arms = {
            row.id: (row.study_arm, row.study_arm_source, row.study_arm_assigned_at is not None)
            for row in conn.execute(text(
                "SELECT id, study_arm, study_arm_source, study_arm_assigned_at FROM children"
            ))
        }
    assert [tuple(p) for p in policies] == [
        (old, "adaptive"), (fixed_first, "fixed"), (fixed_first, "adaptive"),
    ]
    assert arms == {
        old: ("adaptive", "backfilled", True),
        fixed_first: ("fixed", "backfilled", True),
        never_read: (None, None, False),
    }
