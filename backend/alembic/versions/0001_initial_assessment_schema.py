"""Initial assessment schema (D1-3).

Written by hand to match docs/assessment-plan.md section 3 and the D1-3 ticket.
Enum columns are text with named CHECK constraints (no native Postgres enum types), so
downgrade only has to drop tables. Constraint and index names are spelled out with op.f()
so they are final and do not depend on the naming convention being applied again.

Revision ID: 0001
Revises:
Create Date: 2026-11-22
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    # --- People ---------------------------------------------------------------------------
    op.create_table(
        "parents",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("auth_provider", sa.String(length=64), nullable=False),
        _created_at(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_parents")),
        sa.UniqueConstraint("email", name=op.f("uq_parents_email")),
    )
    op.create_table(
        "children",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("birth_date", sa.Date(), nullable=False),
        sa.Column("grade", sa.SmallInteger(), nullable=False),
        sa.Column("consent_audio", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["parent_id"], ["parents.id"],
            name=op.f("fk_children_parent_id_parents"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_children")),
    )

    # --- Sessions -------------------------------------------------------------------------
    op.create_table(
        "assessment_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status", sa.String(length=32), server_default=sa.text("'in_progress'"),
            nullable=False,
        ),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("final_reading_profile", sa.String(length=32), nullable=True),
        sa.Column("comprehension_status", sa.String(length=32), nullable=True),
        sa.Column("decoding_level", sa.SmallInteger(), nullable=True),
        sa.Column("passage_level", sa.SmallInteger(), nullable=True),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_assessment_sessions_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assessment_sessions")),
    )
    op.create_index(
        op.f("ix_assessment_sessions_child_id_started_at"),
        "assessment_sessions", ["child_id", "started_at"],
    )

    op.create_table(
        "stage_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("stage_no", sa.SmallInteger(), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(length=17), nullable=True),
        sa.Column("score_json", postgresql.JSONB(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "outcome IN ('pass', 'fail', 'borderline', 'skipped', 'insufficient_data')",
            name=op.f("ck_stage_runs_stage_outcome"),
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["assessment_sessions.id"],
            name=op.f("fk_stage_runs_session_id_assessment_sessions"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stage_runs")),
    )

    # --- Content bank ---------------------------------------------------------------------
    op.create_table(
        "items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("stage_no", sa.SmallInteger(), nullable=False),
        sa.Column("task_code", sa.String(length=8), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=True),
        sa.Column("prompt_json", postgresql.JSONB(), nullable=False),
        sa.Column("expected_json", postgresql.JSONB(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
    )
    op.create_table(
        "passages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("level", sa.SmallInteger(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_passages")),
    )
    op.create_table(
        "comprehension_questions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("passage_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("options_json", postgresql.JSONB(), nullable=False),
        sa.Column("correct_option", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(
            ["passage_id"], ["passages.id"],
            name=op.f("fk_comprehension_questions_passage_id_passages"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_comprehension_questions")),
    )

    # --- Responses and events -------------------------------------------------------------
    op.create_table(
        "item_responses",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("stage_run_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("correct", sa.Boolean(), nullable=True),
        sa.Column("response_time_ms", sa.Integer(), nullable=True),
        sa.Column("attempt_no", sa.SmallInteger(), server_default=sa.text("1"), nullable=False),
        sa.Column("asr_json", postgresql.JSONB(), nullable=True),
        sa.Column("events_json", postgresql.JSONB(), nullable=True),
        _created_at(),
        sa.CheckConstraint(
            "status IN ('scored', 'unscorable', 'skipped')",
            name=op.f("ck_item_responses_response_status"),
        ),
        sa.CheckConstraint(
            "asr_json IS NULL OR ("
            "asr_json ->> 'asr_model' IS NOT NULL AND asr_json ->> 'pipeline_version' IS NOT NULL)",
            name=op.f("ck_item_responses_asr_json_provenance"),
        ),
        sa.ForeignKeyConstraint(
            ["stage_run_id"], ["stage_runs.id"],
            name=op.f("fk_item_responses_stage_run_id_stage_runs"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["items.id"], name=op.f("fk_item_responses_item_id_items"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_responses")),
    )
    op.create_index(
        op.f("ix_item_responses_stage_run_id"), "item_responses", ["stage_run_id"],
    )

    op.create_table(
        "reading_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("stage_run_id", sa.Integer(), nullable=False),
        sa.Column("word_index", sa.Integer(), nullable=True),
        sa.Column("expected", sa.String(length=100), nullable=True),
        sa.Column("recognized", sa.String(length=100), nullable=True),
        sa.Column("error_type", sa.String(length=25), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("t_start", sa.Float(), nullable=True),
        sa.Column("t_end", sa.Float(), nullable=True),
        sa.CheckConstraint(
            "error_type IN ('phonological_substitution', 'visual_reversal', "
            "'whole_word_guessing', 'hesitation', 'repetition', 'omission')",
            name=op.f("ck_reading_events_error_type"),
        ),
        sa.ForeignKeyConstraint(
            ["stage_run_id"], ["stage_runs.id"],
            name=op.f("fk_reading_events_stage_run_id_stage_runs"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reading_events")),
    )
    op.create_index(
        op.f("ix_reading_events_stage_run_id_error_type"),
        "reading_events", ["stage_run_id", "error_type"],
    )

    # --- Profiles -------------------------------------------------------------------------
    op.create_table(
        "skill_profile_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("scores_json", postgresql.JSONB(), nullable=False),
        sa.Column("confidence_json", postgresql.JSONB(), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["session_id"], ["assessment_sessions.id"],
            name=op.f("fk_skill_profile_snapshots_session_id_assessment_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_skill_profile_snapshots_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_skill_profile_snapshots")),
    )
    op.create_table(
        "error_profile_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("counts_json", postgresql.JSONB(), nullable=False),
        sa.Column("evidence_level", sa.String(length=6), nullable=False),
        _created_at(),
        sa.CheckConstraint(
            "evidence_level IN ('low', 'medium', 'high')",
            name=op.f("ck_error_profile_snapshots_evidence_level"),
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["assessment_sessions.id"],
            name=op.f("fk_error_profile_snapshots_session_id_assessment_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_error_profile_snapshots_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_error_profile_snapshots")),
    )
    op.create_table(
        "learner_profiles",
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("reading_profile", sa.String(length=32), nullable=True),
        sa.Column("decoding_level", sa.SmallInteger(), nullable=True),
        sa.Column("passage_level", sa.SmallInteger(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_learner_profiles_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("child_id", name=op.f("pk_learner_profiles")),
    )


def downgrade() -> None:
    # Reverse dependency order. Indexes go with their tables.
    op.drop_table("learner_profiles")
    op.drop_table("error_profile_snapshots")
    op.drop_table("skill_profile_snapshots")
    op.drop_index(op.f("ix_reading_events_stage_run_id_error_type"), table_name="reading_events")
    op.drop_table("reading_events")
    op.drop_index(op.f("ix_item_responses_stage_run_id"), table_name="item_responses")
    op.drop_table("item_responses")
    op.drop_table("comprehension_questions")
    op.drop_table("passages")
    op.drop_table("items")
    op.drop_table("stage_runs")
    op.drop_index(
        op.f("ix_assessment_sessions_child_id_started_at"), table_name="assessment_sessions"
    )
    op.drop_table("assessment_sessions")
    op.drop_table("children")
    op.drop_table("parents")
