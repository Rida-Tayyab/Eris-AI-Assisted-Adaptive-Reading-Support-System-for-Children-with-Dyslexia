"""Live listening state for the assessment API (ASM-9).

Written by hand, in the same style as 0001-0005.

- assessment_sessions gains listen_state_json: which served items already had one "nothing
  heard" from the speech worker (the child was asked to move closer). The service keeps
  nothing in memory between calls, so this is where it remembers it. Never audio.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-03
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assessment_sessions",
                  sa.Column("listen_state_json", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("assessment_sessions", "listen_state_json")
