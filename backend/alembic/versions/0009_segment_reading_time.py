"""How long each sentence took to read (EVAL-3's reading speed).

Written by hand, in the same style as 0001-0008.

- reading_segments.recording_ms: length of the recording the app sent. It includes the quiet
  before the child starts and the quiet that ends the take (reading_speech.end_silence_s).
- reading_segments.speech_ms: first heard word's start to the last heard word's end, from the
  word recogniser's timings.

Only numbers: the recording itself is still not kept. Both are NULL for segments stored before
this migration (they cannot be filled in later), for segments sent without a recording, and
speech_ms also when the recogniser gave no word timings.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("reading_segments", sa.Column("recording_ms", sa.Integer()))
    op.add_column("reading_segments", sa.Column("speech_ms", sa.Integer()))


def downgrade() -> None:
    op.drop_column("reading_segments", "speech_ms")
    op.drop_column("reading_segments", "recording_ms")
