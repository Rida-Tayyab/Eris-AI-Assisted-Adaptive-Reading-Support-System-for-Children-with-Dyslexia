"""The database tests must fail in CI when Postgres is missing, and only skip on a laptop.

This runs ONE migration test in a child pytest against a port where nothing listens.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Nothing listens on port 1. connect_timeout keeps a slow connection attempt (Windows) short.
NOTHING_LISTENS_HERE = "postgresql+psycopg://eris:eris_dev_password@127.0.0.1:1/eris_test?connect_timeout=3"
ONE_DATABASE_TEST = (
    "backend/tests/test_migrations.py::test_upgrade_creates_all_tables_on_a_fresh_database"
)


def _run_one_database_test(ci: bool) -> tuple[int, str]:
    env = {**os.environ, "TEST_DATABASE_URL": NOTHING_LISTENS_HERE}
    env.pop("CI", None)
    if ci:
        env["CI"] = "true"
    # Output goes to a file, not a pipe: on Windows a pipe can stay open (and hang this test)
    # when the venv's python launcher leaves a child process behind.
    with tempfile.TemporaryFile("w+", encoding="utf-8") as log:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", ONE_DATABASE_TEST, "-q", "-rs"],
            cwd=REPO_ROOT, env=env, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, timeout=90,
        )
        log.seek(0)
        return result.returncode, log.read()


def test_missing_database_fails_the_run_when_ci_is_set():
    code, output = _run_one_database_test(ci=True)
    assert code != 0, output
    assert "not reachable" in output


def test_missing_database_only_skips_when_ci_is_not_set():
    code, output = _run_one_database_test(ci=False)
    assert code == 0, output
    assert "skipped" in output