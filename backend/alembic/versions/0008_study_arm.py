"""Which arm of the adaptive-vs-fixed comparison a child and each session are in (EVAL-2).

Written by hand, in the same style as 0001-0007.

- children.study_arm: "adaptive" or "fixed", assigned once, at the child's first reading session
  (app/interventions/arms.py). NULL until then.
- children.study_arm_source: "random", "forced" (internal testing) or "backfilled" (already
  reading before this migration, so never randomised). Analysis should compare "random" only.
- children.study_arm_assigned_at.
- reading_sessions.policy: the selection policy the session ran under, so sessions group by arm
  without reading the controller snapshot.

Existing sessions get their policy from the snapshot they stored (sessions from before EVAL-1
stored none: they were all adaptive). A child who already has sessions keeps the policy of their
first one, so their experience does not change.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _values(name: str, *values: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True)


def upgrade() -> None:
    op.add_column(
        "children", sa.Column("study_arm", _values("study_arm", "adaptive", "fixed"))
    )
    op.add_column(
        "children",
        sa.Column(
            "study_arm_source", _values("study_arm_source", "random", "forced", "backfilled")
        ),
    )
    op.add_column("children", sa.Column("study_arm_assigned_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        op.f("ck_children_study_arm_has_source"),
        "children",
        "(study_arm IS NULL) = (study_arm_source IS NULL)",
    )

    op.add_column(
        "reading_sessions",
        sa.Column("policy", _values("reading_session_policy", "adaptive", "fixed")),
    )
    op.execute(
        "UPDATE reading_sessions SET policy = "
        "COALESCE(controller_state_json -> 'settings' ->> 'policy', 'adaptive')"
    )
    op.alter_column("reading_sessions", "policy", nullable=False)
    op.execute(
        "UPDATE children SET study_arm = first.policy, study_arm_source = 'backfilled', "
        "study_arm_assigned_at = first.started_at "
        "FROM (SELECT DISTINCT ON (child_id) child_id, policy, started_at "
        "      FROM reading_sessions ORDER BY child_id, started_at, id) AS first "
        "WHERE children.id = first.child_id"
    )


def downgrade() -> None:
    # Dropping a column drops its CHECK constraint with it.
    op.drop_constraint(op.f("ck_children_study_arm_has_source"), "children", type_="check")
    op.drop_column("reading_sessions", "policy")
    op.drop_column("children", "study_arm_assigned_at")
    op.drop_column("children", "study_arm_source")
    op.drop_column("children", "study_arm")
