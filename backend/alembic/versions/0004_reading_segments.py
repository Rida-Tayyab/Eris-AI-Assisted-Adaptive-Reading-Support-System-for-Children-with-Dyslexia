"""Reading segments: one row per segment submitted to a reading session (SCRUM-131).

Written by hand, in the same style as 0001-0003: every constraint name is spelled out with
op.f(). Unique on (session, segment_id) so a retried segment is answered from the stored row
instead of being processed twice; unique on (session, position) to keep the order exact.
Only word-level results are stored (candidate_errors), never audio.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reading_segments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("reading_session_id", sa.Integer(), nullable=False),
        sa.Column("segment_id", sa.String(length=128), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("candidate_errors_json", postgresql.JSONB(), nullable=False),
        sa.Column("interventions_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["reading_session_id"], ["reading_sessions.id"],
            name=op.f("fk_reading_segments_reading_session_id_reading_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reading_segments")),
        sa.UniqueConstraint(
            "reading_session_id", "segment_id",
            name=op.f("uq_reading_segments_reading_session_id_segment_id"),
        ),
        sa.UniqueConstraint(
            "reading_session_id", "position",
            name=op.f("uq_reading_segments_reading_session_id_position"),
        ),
    )


def downgrade() -> None:
    op.drop_table("reading_segments")
