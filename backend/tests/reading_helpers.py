"""Helpers shared by the reading-session API tests (SCRUM-130 onward)."""
import json
import socket

from sqlalchemy import text
from sqlalchemy.engine import Engine

# Trimmed from the Assessment Output Blueprint's worked example ("skills" object).
SKILLS = {
    "blending": {"score": 1.0, "n_scorable": 2, "confidence": "low"},
    "letter_sound": {"score": 0.667, "n_scorable": 3, "confidence": "medium"},
    "sight_word": {"score": 0.75, "n_scorable": 12, "confidence": "high"},
    "nonword": {"score": 0.25, "n_scorable": 4, "confidence": "medium"},
    "comprehension": None,  # not reached
}


def add_assessment(db_engine: Engine, child: int, skills: dict) -> None:
    """A finished assessment that placed the child: its skill snapshot, and the learner profile
    pointing at it (reading sessions are seeded from learner_profiles.last_session_id)."""
    with db_engine.begin() as conn:
        session = conn.execute(text(
            "INSERT INTO assessment_sessions (child_id, config_version, status) "
            "VALUES (:c, '1.1.0', 'finished') RETURNING id"
        ), {"c": child}).scalar_one()
        conn.execute(text(
            "INSERT INTO skill_profile_snapshots (session_id, child_id, scores_json, "
            "confidence_json) VALUES (:s, :c, CAST(:scores AS jsonb), CAST('{}' AS jsonb))"
        ), {"s": session, "c": child, "scores": json.dumps(skills)})
        conn.execute(text(
            "INSERT INTO learner_profiles (child_id, last_session_id) VALUES (:c, :s) "
            "ON CONFLICT (child_id) DO UPDATE SET last_session_id = EXCLUDED.last_session_id"
        ), {"c": child, "s": session})


def count_rows(db_engine: Engine, table: str) -> int:
    with db_engine.connect() as conn:
        return conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]
