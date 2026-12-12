"""Fixed vocabularies stored in the database.

Only values that are part of the data design live here. Anything that is a decision rule
(pass marks, counts, benchmarks) stays in assessment_config.json.
Each enum is stored as text plus a CHECK constraint (see `enum_column` in models.py), so adding
or renaming a value later is a small migration, not a type rebuild.
"""
from enum import StrEnum


class ResponseStatus(StrEnum):
    """Status of a child's answer. Every answer is now scored (correct or wrong); no response
    counts as wrong (reason=no_response, in events_json)."""

    SCORED = "scored"
    # No longer written. Kept so rows stored before every answer was scored still load.
    UNSCORABLE = "unscorable"
    SKIPPED = "skipped"


class StageOutcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    BORDERLINE = "borderline"
    SKIPPED = "skipped"
    INSUFFICIENT_DATA = "insufficient_data"


class ErrorType(StrEnum):
    PHONOLOGICAL_SUBSTITUTION = "phonological_substitution"
    VISUAL_REVERSAL = "visual_reversal"
    WHOLE_WORD_GUESSING = "whole_word_guessing"
    HESITATION = "hesitation"
    REPETITION = "repetition"
    OMISSION = "omission"


class EvidenceLevel(StrEnum):
    """How much evidence sits behind an error profile snapshot (values from the D1-3 ticket)."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ReadingSessionStatus(StrEnum):
    """Life cycle of an adaptive reading session (SCRUM-129), distinct from an assessment."""

    IN_PROGRESS = "in_progress"
    CLOSED = "closed"


class StudyArm(StrEnum):
    """The two selection policies being compared (EVAL-2). Must match eris_intervention's
    POLICIES (backend/tests/test_study_arms.py checks this)."""

    ADAPTIVE = "adaptive"
    FIXED = "fixed"


class StudyArmSource(StrEnum):
    """How a child's arm was chosen. Only "random" children were randomised."""

    RANDOM = "random"
    FORCED = "forced"          # set on purpose, for internal testing
    BACKFILLED = "backfilled"  # already reading before arms existed


class InterventionOutcome(StrEnum):
    """Where an intervention record is in its life cycle. Must match eris_intervention's
    OUTCOME_* values exactly (backend/tests/test_reading_persistence.py checks this).
    "pending" and the two unresolved outcomes keep reward NULL; only "resolved" has one."""

    PENDING = "pending"
    RESOLVED = "resolved"
    INCONCLUSIVE = "inconclusive"
    SESSION_ENDED = "session_ended"
