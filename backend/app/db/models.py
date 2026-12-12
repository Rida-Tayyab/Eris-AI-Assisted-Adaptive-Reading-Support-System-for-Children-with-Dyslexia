"""SQLAlchemy 2 models for the assessment module (schema: docs/assessment-plan.md, section 3).

Rules kept here (see CLAUDE.md):
- No column holds raw audio. Only word-level results are stored.
- No decision thresholds: no range checks on levels or scores. Those live in assessment_config.json.
- Enum values come from app.db.enums and are enforced with CHECK constraints.
- `asr_json` must name the ASR model and pipeline version so results can be reproduced.
"""
from datetime import date, datetime
from enum import Enum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.db.enums import (
    ErrorType,
    EvidenceLevel,
    InterventionOutcome,
    ReadingSessionStatus,
    ResponseStatus,
    StageOutcome,
    StudyArm,
    StudyArmSource,
)

# Predictable constraint and index names, so migrations and downgrades are reproducible.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}

# Keys every stored ASR result must carry, so a result can be reproduced later.
ASR_JSON_REQUIRED_KEYS = ("asr_model", "pipeline_version")


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def enum_column(enum_cls: type[Enum], name: str) -> SAEnum:
    """Text column limited to the enum's values by a named CHECK constraint."""
    return SAEnum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda cls: [member.value for member in cls],
    )


def created_at_column() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def fk(target: str, *, nullable: bool = False) -> Mapped[int]:
    """Integer foreign key; rows owned by a child are removed with the child."""
    return mapped_column(ForeignKey(target, ondelete="CASCADE"), nullable=nullable)


# --- People ------------------------------------------------------------------------------------


class Parent(Base):
    __tablename__ = "parents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    auth_provider: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = created_at_column()


class Child(Base):
    __tablename__ = "children"
    __table_args__ = (
        CheckConstraint(
            "(study_arm IS NULL) = (study_arm_source IS NULL)", name="study_arm_has_source"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_id: Mapped[int] = fk("parents.id")
    display_name: Mapped[str] = mapped_column(String(120))
    birth_date: Mapped[date] = mapped_column(Date)
    grade: Mapped[int] = mapped_column(SmallInteger)
    # Audio may be kept only when this is true AND DEBUG_STORE_AUDIO is on (see CLAUDE.md).
    consent_audio: Mapped[bool] = mapped_column(
        Boolean, server_default=sql_text("false"), nullable=False
    )
    created_at: Mapped[datetime] = created_at_column()
    # EVAL-2: which selection policy this child's reading sessions run under, assigned once at
    # the first one (app/interventions/arms.py). Not shown to the child or sent to the app.
    study_arm: Mapped[StudyArm | None] = mapped_column(enum_column(StudyArm, "study_arm"))
    study_arm_source: Mapped[StudyArmSource | None] = mapped_column(
        enum_column(StudyArmSource, "study_arm_source")
    )
    study_arm_assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Sessions ----------------------------------------------------------------------------------


class AssessmentSession(Base):
    __tablename__ = "assessment_sessions"
    __table_args__ = (
        Index("ix_assessment_sessions_child_id_started_at", "child_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    child_id: Mapped[int] = fk("children.id")
    started_at: Mapped[datetime] = created_at_column()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Free text on purpose: the set of session states is not fixed yet.
    status: Mapped[str] = mapped_column(
        String(32), server_default=sql_text("'in_progress'"), nullable=False
    )
    # Version of assessment_config.json used for this session.
    config_version: Mapped[str] = mapped_column(String(32))
    # Profile keys come from assessment_config.json ("reading_profiles"), so they are not an enum.
    final_reading_profile: Mapped[str | None] = mapped_column(String(32))
    comprehension_status: Mapped[str | None] = mapped_column(String(32))
    decoding_level: Mapped[int | None] = mapped_column(SmallInteger)
    passage_level: Mapped[int | None] = mapped_column(SmallInteger)
    # The state machine's final decision (D2-2 Decision), set when the session finishes.
    decision_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Live listening (ASM-9): {"move_closer": ["item:12:1", ...]}, the served items whose first
    # listen heard nothing (the next "nothing heard" for one of them is stored as no_response).
    listen_state_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class StageRun(Base):
    __tablename__ = "stage_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = fk("assessment_sessions.id")
    stage_no: Mapped[int] = mapped_column(SmallInteger)
    started_at: Mapped[datetime] = created_at_column()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[StageOutcome | None] = mapped_column(
        enum_column(StageOutcome, "stage_outcome")
    )
    score_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    duration_ms: Mapped[int | None] = mapped_column(Integer)


# --- Content bank ------------------------------------------------------------------------------


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Stable identifier from the seed files (for example "1A_01"); the seed loader upserts on it.
    seed_key: Mapped[str] = mapped_column(String(32), unique=True)
    stage_no: Mapped[int] = mapped_column(SmallInteger)
    task_code: Mapped[str] = mapped_column(String(8))
    # Which pool the item is drawn from (core, reserve, practice, ladder, spare, ...).
    pool: Mapped[str] = mapped_column(String(16))
    level: Mapped[int | None] = mapped_column(SmallInteger)
    prompt_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    expected_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    active: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"), nullable=False)


class Passage(Base):
    __tablename__ = "passages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seed_key: Mapped[str] = mapped_column(String(32), unique=True)
    level: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    word_count: Mapped[int] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, server_default=sql_text("true"), nullable=False)


class ComprehensionQuestion(Base):
    __tablename__ = "comprehension_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seed_key: Mapped[str] = mapped_column(String(32), unique=True)
    passage_id: Mapped[int] = fk("passages.id")
    # Question kinds come from assessment_config.json (stage5.question_types).
    type: Mapped[str] = mapped_column(String(32))
    question: Mapped[str] = mapped_column(Text)
    # List of {"id": ..., "text": ...}; correct_option holds the id of the one right answer.
    options_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    correct_option: Mapped[str] = mapped_column(String(32))


# --- Responses and events ----------------------------------------------------------------------


class ItemResponse(Base):
    """One answer: to a content-bank item, a Stage 3 passage or a Stage 5 question (exactly one)."""

    __tablename__ = "item_responses"
    __table_args__ = (
        Index("ix_item_responses_stage_run_id", "stage_run_id"),
        # When ASR output is stored it must name the model and pipeline version (reproducibility).
        CheckConstraint(
            "asr_json IS NULL OR ("
            "asr_json ->> 'asr_model' IS NOT NULL AND asr_json ->> 'pipeline_version' IS NOT NULL)",
            name="asr_json_provenance",
        ),
        CheckConstraint(
            "(item_id IS NOT NULL)::int + (passage_id IS NOT NULL)::int "
            "+ (question_id IS NOT NULL)::int = 1",
            name="one_response_target",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stage_run_id: Mapped[int] = fk("stage_runs.id")
    item_id: Mapped[int | None] = mapped_column(ForeignKey("items.id"))
    passage_id: Mapped[int | None] = mapped_column(ForeignKey("passages.id"))
    question_id: Mapped[int | None] = mapped_column(ForeignKey("comprehension_questions.id"))
    status: Mapped[ResponseStatus] = mapped_column(enum_column(ResponseStatus, "response_status"))
    # Always set for item and question answers; null for a passage reading (measured in
    # asr_json) and for rows stored with the old unscorable or skipped status.
    correct: Mapped[bool | None] = mapped_column(Boolean)
    response_time_ms: Mapped[int | None] = mapped_column(Integer)
    attempt_no: Mapped[int] = mapped_column(
        SmallInteger, server_default=sql_text("1"), nullable=False
    )
    asr_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    events_json: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at_column()


class ReadingEvent(Base):
    """One aligned word from a reading task. A null error_type means the word was read correctly."""

    __tablename__ = "reading_events"
    __table_args__ = (
        Index("ix_reading_events_stage_run_id_error_type", "stage_run_id", "error_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stage_run_id: Mapped[int] = fk("stage_runs.id")
    word_index: Mapped[int | None] = mapped_column(Integer)
    expected: Mapped[str | None] = mapped_column(String(100))
    recognized: Mapped[str | None] = mapped_column(String(100))
    error_type: Mapped[ErrorType | None] = mapped_column(enum_column(ErrorType, "error_type"))
    confidence: Mapped[float | None] = mapped_column(Float)
    # Seconds from the start of the recording.
    t_start: Mapped[float | None] = mapped_column(Float)
    t_end: Mapped[float | None] = mapped_column(Float)


# --- Profiles ----------------------------------------------------------------------------------


class SkillProfileSnapshot(Base):
    __tablename__ = "skill_profile_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = fk("assessment_sessions.id")
    child_id: Mapped[int] = fk("children.id")
    # The blueprint's "skills" object (read by the reading sessions to seed learner state).
    scores_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # {skill: confidence or null}.
    confidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The full skill profile snapshot (blueprint section 4).
    snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at_column()


class ErrorProfileSnapshot(Base):
    __tablename__ = "error_profile_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = fk("assessment_sessions.id")
    child_id: Mapped[int] = fk("children.id")
    counts_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    evidence_level: Mapped[EvidenceLevel] = mapped_column(
        enum_column(EvidenceLevel, "evidence_level")
    )
    # The full error profile snapshot (counts, rates, top_error_types; see profile_models.py).
    snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at_column()


class LearnerProfile(Base):
    """Current state per child; one row per child."""

    __tablename__ = "learner_profiles"

    child_id: Mapped[int] = mapped_column(
        ForeignKey("children.id", ondelete="CASCADE"), primary_key=True
    )
    reading_profile: Mapped[str | None] = mapped_column(String(32))
    decoding_level: Mapped[int | None] = mapped_column(SmallInteger)
    passage_level: Mapped[int | None] = mapped_column(SmallInteger)
    # The session behind the current values; not moved by an insufficient_data session.
    last_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("assessment_sessions.id", ondelete="SET NULL")
    )
    # The full learner profile (blueprint section 3).
    profile_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# --- Adaptive reading sessions (SCRUM-129) -----------------------------------------------------
# The adaptive intervention engine's own tables, kept separate from the assessment's
# learner_profiles. Shapes mirror eris_intervention: LearnerState (skill_profile,
# error_profile, intervention_history), the per-child effectiveness matrix, and the
# InterventionController snapshot. Values (Q-values, weights) are not range-checked here:
# decision thresholds live in assessment_config.json.


class ReadingSession(Base):
    """One adaptive reading session for a child (distinct from an AssessmentSession)."""

    __tablename__ = "reading_sessions"
    __table_args__ = (
        Index("ix_reading_sessions_child_id_started_at", "child_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    child_id: Mapped[int] = fk("children.id")
    started_at: Mapped[datetime] = created_at_column()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[ReadingSessionStatus] = mapped_column(
        enum_column(ReadingSessionStatus, "reading_session_status"),
        server_default=sql_text("'in_progress'"),
    )
    # Version of assessment_config.json used for this session.
    config_version: Mapped[str] = mapped_column(String(32))
    # InterventionController.snapshot(): {"version", "settings", "state"}. The settings
    # are the ones the session started with, so a resumed session keeps them.
    controller_state_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The passage library id the session reads (SCRUM-186, app/reading/passages.py); None only
    # for sessions from before it was stored, until their passage is first asked for.
    passage_id: Mapped[str | None] = mapped_column(String(32))
    # The selection policy this session ran under (EVAL-2): the child's arm.
    policy: Mapped[StudyArm] = mapped_column(enum_column(StudyArm, "reading_session_policy"))


class LearnerInterventionState(Base):
    """A child's adaptive-engine profile, carried across reading sessions; one row per child."""

    __tablename__ = "learner_intervention_states"

    child_id: Mapped[int] = mapped_column(
        ForeignKey("children.id", ondelete="CASCADE"), primary_key=True
    )
    skill_profile_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # JSON rather than per-type columns: the engine may record error types it has no
    # intervention for (eris_intervention.on_error_detected counts any type it is given).
    error_profile_json: Mapped[dict[str, Any]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EffectivenessCell(Base):
    """One cell of a child's effectiveness matrix: the current estimate for one intervention
    on one error type."""

    __tablename__ = "effectiveness_cells"
    __table_args__ = (
        UniqueConstraint(
            "child_id", "error_type", "intervention_id",
            name="uq_effectiveness_cells_child_id_error_type_intervention_id",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    child_id: Mapped[int] = fk("children.id")
    error_type: Mapped[ErrorType] = mapped_column(enum_column(ErrorType, "error_type"))
    # A plain string, not an enum: the intervention library can grow (eris_intervention).
    intervention_id: Mapped[str] = mapped_column(String(64))
    q_value: Mapped[float] = mapped_column(Float)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class InterventionHistoryEntry(Base):
    """One entry of a child's intervention_history, in order (position). Keeps the outcome
    life cycle (pending / resolved / inconclusive / session_ended), not just the reward:
    reward is set exactly when the outcome is "resolved"."""

    __tablename__ = "intervention_records"
    __table_args__ = (
        UniqueConstraint(
            "child_id", "position", name="uq_intervention_records_child_id_position"
        ),
        CheckConstraint(
            "(reward IS NOT NULL) = (outcome = 'resolved')", name="reward_iff_resolved"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    child_id: Mapped[int] = fk("children.id")
    # The session the intervention was shown in. Nullable: history that predates
    # reading sessions (e.g. imported from a local state file) has no session.
    reading_session_id: Mapped[int | None] = fk("reading_sessions.id", nullable=True)
    # 0-based index in intervention_history. Order matters: recovery resolution takes the
    # newest pending record, so reload must restore the exact order.
    position: Mapped[int] = mapped_column(Integer)
    error_type: Mapped[ErrorType] = mapped_column(enum_column(ErrorType, "error_type"))
    intervention_id: Mapped[str] = mapped_column(String(64))
    reward: Mapped[float | None] = mapped_column(Float)
    outcome: Mapped[InterventionOutcome] = mapped_column(
        enum_column(InterventionOutcome, "intervention_outcome")
    )
    created_at: Mapped[datetime] = created_at_column()


class ReadingSegment(Base):
    """One segment submitted to a reading session (SCRUM-131), in order. Stores what was
    sent and what the engine triggered, so a retried segment_id is answered from here
    instead of being processed a second time."""

    __tablename__ = "reading_segments"
    __table_args__ = (
        UniqueConstraint(
            "reading_session_id", "segment_id",
            name="uq_reading_segments_reading_session_id_segment_id",
        ),
        UniqueConstraint(
            "reading_session_id", "position",
            name="uq_reading_segments_reading_session_id_position",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    reading_session_id: Mapped[int] = fk("reading_sessions.id")
    segment_id: Mapped[str] = mapped_column(String(128))
    # 0-based order within the session (the controller's segments_seen before this one).
    position: Mapped[int] = mapped_column(Integer)
    # The candidate_errors as received (word-level results only; never audio).
    candidate_errors_json: Mapped[list[Any]] = mapped_column(JSONB)
    # The controller's triggered interventions for this segment, as returned.
    interventions_json: Mapped[list[Any]] = mapped_column(JSONB)
    # Reading time (migration 0009), never the audio itself: the length of the recording, and
    # first to last heard word. None when there was no recording or no word timings.
    recording_ms: Mapped[int | None] = mapped_column(Integer)
    speech_ms: Mapped[int | None] = mapped_column(Integer)
    # False: no word-level result for this recording, so no errors does not mean the words were
    # read as written. None when there was no recording (or it predates migration 0010).
    words_recognised: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime] = created_at_column()
