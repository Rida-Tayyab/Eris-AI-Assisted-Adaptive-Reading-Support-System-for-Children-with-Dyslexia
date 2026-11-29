"""Storage for the assessment API (D2-4).

Written by hand, in the same style as 0001-0004.

- item_responses can now hold a Stage 3 passage reading or a Stage 5 question answer, which live
  in their own content tables: item_id becomes nullable and passage_id / question_id are added,
  with a CHECK that exactly one of the three is set.
- The profile tables keep their columns (scores_json stays the blueprint's "skills" object, which
  the reading sessions already read) and gain the full blueprint objects: snapshot_json on both
  snapshot tables, profile_json and last_session_id on learner_profiles.
- assessment_sessions gains decision_json: the state machine's final decision for the session.
- last_session_id is filled in for children assessed before this revision: their latest skill
  snapshot's session (reading sessions find the snapshot through this pointer).

Only word-level results and metrics are stored, never audio.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_ONE_TARGET = (
    "(item_id IS NOT NULL)::int + (passage_id IS NOT NULL)::int "
    "+ (question_id IS NOT NULL)::int = 1"
)


def upgrade() -> None:
    op.alter_column("item_responses", "item_id", existing_type=sa.Integer(), nullable=True)
    op.add_column("item_responses", sa.Column("passage_id", sa.Integer(), nullable=True))
    op.add_column("item_responses", sa.Column("question_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_item_responses_passage_id_passages"),
        "item_responses", "passages", ["passage_id"], ["id"],
    )
    op.create_foreign_key(
        op.f("fk_item_responses_question_id_comprehension_questions"),
        "item_responses", "comprehension_questions", ["question_id"], ["id"],
    )
    op.create_check_constraint(
        op.f("ck_item_responses_one_response_target"), "item_responses", _ONE_TARGET
    )

    op.add_column("assessment_sessions", sa.Column("decision_json", postgresql.JSONB()))
    op.add_column("skill_profile_snapshots", sa.Column("snapshot_json", postgresql.JSONB()))
    op.add_column("error_profile_snapshots", sa.Column("snapshot_json", postgresql.JSONB()))
    op.add_column("learner_profiles", sa.Column("profile_json", postgresql.JSONB()))
    op.add_column("learner_profiles", sa.Column("last_session_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_learner_profiles_last_session_id_assessment_sessions"),
        "learner_profiles", "assessment_sessions", ["last_session_id"], ["id"],
        ondelete="SET NULL",
    )
    # Children assessed before this revision: point at the session of their latest skill
    # snapshot, so they can still start reading sessions. An existing pointer is kept.
    op.execute(
        """
        INSERT INTO learner_profiles (child_id, last_session_id)
        SELECT DISTINCT ON (child_id) child_id, session_id
        FROM skill_profile_snapshots
        ORDER BY child_id, id DESC
        ON CONFLICT (child_id) DO UPDATE SET last_session_id = EXCLUDED.last_session_id
        WHERE learner_profiles.last_session_id IS NULL
        """
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_learner_profiles_last_session_id_assessment_sessions"),
        "learner_profiles", type_="foreignkey",
    )
    op.drop_column("learner_profiles", "last_session_id")
    op.drop_column("learner_profiles", "profile_json")
    op.drop_column("error_profile_snapshots", "snapshot_json")
    op.drop_column("skill_profile_snapshots", "snapshot_json")
    op.drop_column("assessment_sessions", "decision_json")

    op.drop_constraint(
        op.f("ck_item_responses_one_response_target"), "item_responses", type_="check"
    )
    op.drop_constraint(
        op.f("fk_item_responses_question_id_comprehension_questions"),
        "item_responses", type_="foreignkey",
    )
    op.drop_constraint(
        op.f("fk_item_responses_passage_id_passages"), "item_responses", type_="foreignkey"
    )
    op.drop_column("item_responses", "question_id")
    op.drop_column("item_responses", "passage_id")
    # Only valid while no passage or question responses are stored.
    op.alter_column("item_responses", "item_id", existing_type=sa.Integer(), nullable=False)
