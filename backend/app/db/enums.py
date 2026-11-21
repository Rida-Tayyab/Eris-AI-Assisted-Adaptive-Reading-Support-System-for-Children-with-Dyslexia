"""Fixed vocabularies stored in the database.

Only values that are part of the data design live here. Anything that is a decision rule
(pass marks, counts, benchmarks) stays in assessment_config.json.
Each enum is stored as text plus a CHECK constraint (see `enum_column` in models.py), so adding
or renaming a value later is a small migration, not a type rebuild.
"""
from enum import StrEnum


class ResponseStatus(StrEnum):
    """Whether a child's answer could be scored. Unscorable never counts as wrong."""

    SCORED = "scored"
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
