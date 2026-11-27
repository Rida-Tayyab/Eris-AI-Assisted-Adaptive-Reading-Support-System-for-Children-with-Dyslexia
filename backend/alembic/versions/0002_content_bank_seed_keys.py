"""Content bank: stable seed keys and item pools (D1-4).

The seed loader needs a stable identifier per content row so that running it twice updates
rows instead of duplicating them, and the engine needs to know which pool an item belongs to
(core, reserve, practice, ladder, spare, ...). Both are added here.

The content tables are empty before D1-4. The backfill below only matters for a database where
rows already exist (inserted by hand, or left over after a downgrade and upgrade). Those rows get
a `legacy-<id>` key, pool 'unassigned', and are switched off (active = false), so the engine never
draws them next to the freshly seeded copies. Their ids stay, so recorded responses stay linked.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-22
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SEEDED_TABLES = ("items", "passages", "comprehension_questions")


def upgrade() -> None:
    op.add_column("items", sa.Column("pool", sa.String(length=16), nullable=True))
    for table in SEEDED_TABLES:
        op.add_column(table, sa.Column("seed_key", sa.String(length=32), nullable=True))

    # Existing rows (none on a fresh database): keep them, but retire them.
    op.execute("UPDATE items SET seed_key = 'legacy-' || id, pool = 'unassigned', active = false")
    op.execute("UPDATE passages SET seed_key = 'legacy-' || id, active = false")
    op.execute("UPDATE comprehension_questions SET seed_key = 'legacy-' || id")

    for table in SEEDED_TABLES:
        op.alter_column(table, "seed_key", nullable=False)
        op.create_unique_constraint(op.f(f"uq_{table}_seed_key"), table, ["seed_key"])
    op.alter_column("items", "pool", nullable=False)


def downgrade() -> None:
    op.drop_column("items", "pool")
    for table in reversed(SEEDED_TABLES):
        op.drop_constraint(op.f(f"uq_{table}_seed_key"), table, type_="unique")
        op.drop_column(table, "seed_key")
