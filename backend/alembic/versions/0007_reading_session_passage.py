"""Reading sessions remember their passage (SCRUM-186).

Written by hand, in the same style as 0001-0006.

reading_sessions.passage_id: the passage library id (e.g. "PASS_001") the session reads, picked
when it starts (app/reading/passages.py). Nullable: sessions from before this column get one the
first time their passage is asked for.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-04
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reading_sessions", sa.Column("passage_id", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("reading_sessions", "passage_id")
