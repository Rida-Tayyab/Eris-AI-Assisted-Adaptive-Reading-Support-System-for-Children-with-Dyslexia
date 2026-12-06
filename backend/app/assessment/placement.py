"""Whether a child has been placed by an assessment (ASM-10).

The assessment places a child once. Later level changes come from reading sessions, never from
another assessment. A child is placed when their learner_profiles row points at the assessment
that placed them (last_session_id). Only a finished assessment that placed the child writes that
row (service._store_profiles). These do not place anyone, so the child may start again:
* an assessment that gave insufficient_data (no speech heard: a microphone problem),
* one stopped early (finished before the state machine decided).

The same rule answers both "may a new assessment start?" (no: assessment_done) and "may a
reading session start?" (yes; otherwise assessment_required), so they can never disagree.
"""
from sqlalchemy.orm import Session

from app.db.models import LearnerProfile


def placed_profile(
    db: Session, child_id: int, *, lock: bool = False
) -> LearnerProfile | None:
    """The child's learner profile row if an assessment has placed them, else None."""
    row = db.get(LearnerProfile, child_id, with_for_update=lock)
    if row is None or row.last_session_id is None:
        return None
    return row
