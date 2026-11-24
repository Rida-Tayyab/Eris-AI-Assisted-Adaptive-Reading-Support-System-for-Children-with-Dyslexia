"""Adaptive reading sessions and intervention persistence (SCRUM-129).

Written by hand, in the same style as 0001: enum columns are text with named CHECK
constraints, and every constraint and index name is spelled out with op.f().

- reading_sessions: one adaptive reading session (distinct from assessment_sessions),
  holding the InterventionController snapshot between HTTP requests.
- learner_intervention_states: one row per child - skill and error profile.
- effectiveness_cells: one row per child + error type + intervention - the Q-value.
- intervention_records: intervention history in order, keeping the outcome life cycle;
  reward is set exactly when outcome = 'resolved'.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-24
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_ERROR_TYPES = (
    "'phonological_substitution', 'visual_reversal', 'whole_word_guessing', "
    "'hesitation', 'repetition', 'omission'"
)


def _updated_at() -> sa.Column:
    return sa.Column(
        "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "reading_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status", sa.String(length=11), server_default=sa.text("'in_progress'"),
            nullable=False,
        ),
        sa.Column("config_version", sa.String(length=32), nullable=False),
        sa.Column("controller_state_json", postgresql.JSONB(), nullable=False),
        sa.CheckConstraint(
            "status IN ('in_progress', 'closed')",
            name=op.f("ck_reading_sessions_reading_session_status"),
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_reading_sessions_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reading_sessions")),
    )
    op.create_index(
        op.f("ix_reading_sessions_child_id_started_at"), "reading_sessions",
        ["child_id", "started_at"],
    )

    op.create_table(
        "learner_intervention_states",
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("skill_profile_json", postgresql.JSONB(), nullable=False),
        sa.Column("error_profile_json", postgresql.JSONB(), nullable=False),
        _updated_at(),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_learner_intervention_states_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("child_id", name=op.f("pk_learner_intervention_states")),
    )

    op.create_table(
        "effectiveness_cells",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(length=25), nullable=False),
        sa.Column("intervention_id", sa.String(length=64), nullable=False),
        sa.Column("q_value", sa.Float(), nullable=False),
        _updated_at(),
        sa.CheckConstraint(
            f"error_type IN ({_ERROR_TYPES})", name=op.f("ck_effectiveness_cells_error_type"),
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_effectiveness_cells_child_id_children"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_effectiveness_cells")),
        sa.UniqueConstraint(
            "child_id", "error_type", "intervention_id",
            name=op.f("uq_effectiveness_cells_child_id_error_type_intervention_id"),
        ),
    )

    op.create_table(
        "intervention_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("child_id", sa.Integer(), nullable=False),
        sa.Column("reading_session_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("error_type", sa.String(length=25), nullable=False),
        sa.Column("intervention_id", sa.String(length=64), nullable=False),
        sa.Column("reward", sa.Float(), nullable=True),
        sa.Column("outcome", sa.String(length=13), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"error_type IN ({_ERROR_TYPES})", name=op.f("ck_intervention_records_error_type"),
        ),
        sa.CheckConstraint(
            "outcome IN ('pending', 'resolved', 'inconclusive', 'session_ended')",
            name=op.f("ck_intervention_records_intervention_outcome"),
        ),
        sa.CheckConstraint(
            "(reward IS NOT NULL) = (outcome = 'resolved')",
            name=op.f("ck_intervention_records_reward_iff_resolved"),
        ),
        sa.ForeignKeyConstraint(
            ["child_id"], ["children.id"],
            name=op.f("fk_intervention_records_child_id_children"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reading_session_id"], ["reading_sessions.id"],
            name=op.f("fk_intervention_records_reading_session_id_reading_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_intervention_records")),
        sa.UniqueConstraint(
            "child_id", "position", name=op.f("uq_intervention_records_child_id_position"),
        ),
    )


def downgrade() -> None:
    # Reverse dependency order. Indexes go with their tables.
    op.drop_table("intervention_records")
    op.drop_table("effectiveness_cells")
    op.drop_table("learner_intervention_states")
    op.drop_index(op.f("ix_reading_sessions_child_id_started_at"), table_name="reading_sessions")
    op.drop_table("reading_sessions")
