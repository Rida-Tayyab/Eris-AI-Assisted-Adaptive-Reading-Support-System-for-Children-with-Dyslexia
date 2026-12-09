"""Which arm of the adaptive-vs-fixed comparison a child is in (EVAL-2).

The unit is the child, not the session, so one child's experience stays the same:
- The arm is assigned once, at the child's first reading session, and stored on the child row
  with how it was chosen. Every later session runs under it.
- Random by default; the share given the fixed policy is assessment_config.json
  study.fixed_arm_share. Each child is drawn independently, so a small group can come out
  uneven.
- Internal testing can force the arm of a child who has none yet, with `policy` on
  POST /reading-sessions or with ERIS_FORCE_ARM. Forced children are stored as "forced" so
  analysis can leave them out.
- Asking for the other policy for a child who already has an arm is refused (ArmConflict): it
  would mix the two experiences, and their records could no longer be grouped.

Nothing here commits, and the caller must hold the lock on the child row.
"""
import random
from collections.abc import Mapping
from typing import Any

from sqlalchemy import func

from app.config import get_config, get_settings
from app.db.enums import StudyArm, StudyArmSource
from app.db.models import Child

_RNG = random.SystemRandom()


class ArmConflict(Exception):
    """The child is already in the other arm."""

    def __init__(self, arm: str) -> None:
        super().__init__(f"this child is in the {arm} arm")
        self.arm = arm


def fixed_arm_share(config: Mapping[str, Any] | None = None) -> float:
    """The probability that a newly assigned child gets the fixed policy (0 to 1)."""
    share = (get_config() if config is None else config)["study"]["fixed_arm_share"]
    if isinstance(share, bool) or not isinstance(share, int | float) or not 0 <= share <= 1:
        raise ValueError(f"study.fixed_arm_share must be a number from 0 to 1, got {share!r}")
    return float(share)


def arm_for_child(child: Child, requested: str | None = None) -> str:
    """The arm this child's next session runs under, assigning one if they have none."""
    if child.study_arm is not None:
        if requested is not None and requested != child.study_arm:
            raise ArmConflict(child.study_arm.value)
        return child.study_arm.value

    forced = requested or get_settings().force_arm
    if forced is not None:
        arm, source = StudyArm(forced), StudyArmSource.FORCED
    else:
        arm = StudyArm.FIXED if _RNG.random() < fixed_arm_share() else StudyArm.ADAPTIVE
        source = StudyArmSource.RANDOM
    child.study_arm = arm
    child.study_arm_source = source
    child.study_arm_assigned_at = func.now()
    return arm.value
