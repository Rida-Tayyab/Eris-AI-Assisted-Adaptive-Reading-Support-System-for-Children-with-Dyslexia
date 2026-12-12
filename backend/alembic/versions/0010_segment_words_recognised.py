"""Whether the word recogniser ran on each recorded sentence (RS-3 review).

Written by hand, in the same style as 0001-0009.

- reading_segments.words_recognised: false when the analysis had no word-level result (the
  recogniser failed, or the pipeline ran phone-only). Without it, a sentence with no stored
  errors could not be told apart from one read as written.

NULL for segments stored before this migration and for segments sent without a recording.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-09
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reading_segments", sa.Column("words_recognised", sa.Boolean()))


def downgrade() -> None:
    op.drop_column("reading_segments", "words_recognised")
