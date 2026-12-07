"""Starting an adaptive reading session (SCRUM-130).

Rules:
- A child without saved engine state must have been placed by an assessment first (the same
  rule that refuses a second assessment, app/assessment/placement.py): the
  skill_profile_snapshots row of the session their learner profile points to
  (learner_profiles.last_session_id). The assessment runs once per child (ASM-10); one that
  gave insufficient_data places nobody, so it can never seed a reading session. Without one
  the session is refused (AssessmentRequired).
- A child with saved engine state continues from it and is never re-seeded: later level
  changes come from reading sessions, not from the assessment.
- A child with no saved state is seeded once, from that snapshot (skill profile) plus the
  shared evidence-based matrix.
- The reply carries the learner profile's reading_environment (ASM-11), so the app shows the
  text the way the assessment found best; the passage is picked by its passage_level
  (app/reading/passages.py).
- One reading session in progress per child (SessionInProgress carries its id). The child row
  is locked for the check, so two simultaneous requests cannot both open one.
- The selection policy (EVAL-1) is the child's study arm (EVAL-2, app/interventions/arms.py):
  assigned at the first session, kept for all later ones, and stored on the session row
  (reading_sessions.policy) as well as in the controller's settings.

Nothing here commits; the caller (an API request) owns the transaction.
"""
from dataclasses import dataclass
from typing import Any

from eris_intervention.assessment_bridge import seed_learner_state_from_assessment
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.session_bridge import InterventionController
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assessment.placement import placed_profile
from app.config import get_config
from app.db.enums import ReadingSessionStatus
from app.db.models import Child, ReadingSession, SkillProfileSnapshot
from app.interventions.arms import arm_for_child
from app.interventions.persistence import create_reading_session, load_learner, save_learner
from app.reading.passages import pick_passage


class ChildNotFound(LookupError):
    pass


class AssessmentRequired(Exception):
    """The child has no assessment that placed them (no learner profile with a snapshot)."""


class SessionInProgress(Exception):
    def __init__(self, session_id: int) -> None:
        super().__init__(f"reading session {session_id} is already in progress")
        self.session_id = session_id


@dataclass(frozen=True)
class StartedSession:
    session: ReadingSession
    # "assessment": first session, state seeded now; "saved": continued from saved state.
    learner_state_source: str
    # How the text is shown (learner profile reading_environment, ASM-11); None only when the
    # child has no placed learner profile (saved engine state from before the assessment).
    reading_environment: dict[str, Any] | None = None


def assessed_skill_snapshot(db: Session, child_id: int) -> SkillProfileSnapshot | None:
    """The skill snapshot of the assessment behind the child's learner profile, if any."""
    learner = placed_profile(db, child_id)
    if learner is None:
        return None
    return db.scalars(
        select(SkillProfileSnapshot)
        .where(
            SkillProfileSnapshot.child_id == child_id,
            SkillProfileSnapshot.session_id == learner.last_session_id,
        )
        .order_by(SkillProfileSnapshot.id.desc())
        .limit(1)
    ).first()


def start_reading_session(
    db: Session, child_id: int, policy: str | None = None,
) -> StartedSession:
    """policy: only for internal testing. None (what the app sends) means the child's arm."""
    # Lock the child row: serialises concurrent starts for the same child.
    child = db.scalars(select(Child).where(Child.id == child_id).with_for_update()).first()
    if child is None:
        raise ChildNotFound(child_id)

    open_session = db.scalars(
        select(ReadingSession.id).where(
            ReadingSession.child_id == child_id,
            ReadingSession.status == ReadingSessionStatus.IN_PROGRESS,
        )
    ).first()
    if open_session is not None:
        raise SessionInProgress(open_session)

    # Saved state first: a child who is already reading continues without needing the snapshot.
    saved = load_learner(db, child_id)
    if saved is not None:
        learner_state, learner_matrix = saved
        source = "saved"
    else:
        snapshot = assessed_skill_snapshot(db, child_id)
        if snapshot is None:
            raise AssessmentRequired(child_id)
        # scores_json is the Assessment Output Blueprint's "skills" object
        # ({skill: {"score": float | None, ...} | None}), as the assessment's finish writes it
        # (service._store_profiles); test_reading_sessions_are_seeded_from_the_assessment
        # checks the round trip.
        learner_state = seed_learner_state_from_assessment({"skills": snapshot.scores_json})
        learner_matrix = new_learner_matrix(build_shared_matrix())
        source = "assessment"

    # Only now that the session is really going to start (the child row is still locked).
    arm = arm_for_child(child, requested=policy)
    controller = InterventionController(learner_state, learner_matrix, policy=arm)
    row = create_reading_session(
        db, child_id, controller, config_version=get_config()["config_version"]
    )
    # The passage it reads, by the child's passage level (SCRUM-186).
    row.passage_id = pick_passage(db, child_id, exclude_session=row.id)
    db.flush()
    if source == "assessment":
        save_learner(db, child_id, learner_state, learner_matrix, reading_session_id=row.id)
    placed = placed_profile(db, child_id)
    environment = (placed.profile_json or {}).get("reading_environment") if placed else None
    return StartedSession(
        session=row, learner_state_source=source, reading_environment=environment
    )
