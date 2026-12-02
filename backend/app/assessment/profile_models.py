"""Typed output models for the profile builder (D2-3).

Field names, enum values and null handling follow "ERIS - Assessment Output Blueprint" (draft
v0.1): section 3 for the learner profile, section 4 for the skill profile snapshot. The error
profile snapshot has no blueprint yet (blueprint section 7); its shape here follows the D2-3 task.

Every model rejects unknown keys, so an extra or renamed key fails loudly. Ranges below are the
blueprint's value ranges, not decision thresholds; thresholds live in assessment_config.json.

`python -m app.assessment.profile_models` (run from backend/) rewrites docs/profile-schema.json.
"""
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.json_schema import models_json_schema

__all__ = [
    "AssessmentProfiles",
    "ComprehensionSkill",
    "ConnectedTextSkill",
    "ErrorCounts",
    "ErrorProfileSnapshot",
    "ErrorTypeCount",
    "FluencySkill",
    "LearnerProfile",
    "LetterIdSkill",
    "LetterSoundSkill",
    "LevelResult",
    "ReadingEnvironment",
    "SchemaModels",
    "SightWordByLevel",
    "SightWordSkill",
    "SkillProfileSnapshot",
    "SkillScore",
    "Skills",
    "StageOutcomeEntry",
    "StageOutcomes",
    "TargetChoice",
    "profile_json_schema",
]

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "docs" / "profile-schema.json"

# --- Enums (blueprint appendix A) ----------------------------------------------------------------

ReadingProfileValue = Literal[
    "emerging_decoder",
    "developing_decoder",
    "developing_reader",
    "growing_fluency",
    "independent_reader",
]
ComprehensionStatusValue = Literal["good", "needs_support", "not_assessed"]
StageOutcomeValue = Literal["pass", "fail", "insufficient_data", "not_reached"]
AssessmentOutcomeValue = Literal["completed", "stopped_at_gate", "insufficient_data"]
InstructionalFocusValue = Literal[
    "phonological_awareness",
    "letter_sound_knowledge",
    "simple_decoding",
    "digraphs_blends_multisyllabic",
    "nonword_decoding",
    "accuracy_fewer_substitutions_omissions",
    "build_speed",
    "smoothness_automaticity",
    "comprehension_strategies",
    "enrichment_higher_level_thinking",
]
ConfidenceValue = Literal["low", "medium", "high"]
EvidenceLevelValue = Literal["low", "medium", "high"]
ErrorTypeValue = Literal[
    "phonological_substitution",
    "visual_reversal",
    "whole_word_guessing",
    "hesitation",
    "repetition",
    "omission",
]
ReadingUnitSizeValue = Literal["word", "phrase", "sentence", "passage_chunk"]
IllustrationDensityValue = Literal["high", "medium", "low", "none"]
LetterSpacingValue = Literal["normal", "wide", "extra_wide"]
ActivityTypeValue = Literal[
    "sound_and_word_practice",
    "word_and_sentence_reading",
    "short_text_reading",
    "passage_reading",
    "extended_reading",
]

# --- Value types ---------------------------------------------------------------------------------

Score = Annotated[float, Field(ge=0.0, le=1.0)]
Count = Annotated[int, Field(ge=0)]
NonNegative = Annotated[float, Field(ge=0.0)]
StageNo = Annotated[int, Field(ge=1, le=5)]
DecodingLevel = Annotated[int, Field(ge=0, le=4)]
TextLevel = Annotated[int, Field(ge=1, le=4)]
# The blueprint says UUID; the current tables use integer keys, so ids are plain strings.
Id = str
Timestamp = AwareDatetime


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --- Skill profile snapshot (blueprint section 4) ------------------------------------------------


class StageOutcomeEntry(_Model):
    outcome: StageOutcomeValue
    score: Score | None
    extra_items_used: bool
    duration_ms: Count | None


class StageOutcomes(_Model):
    s1: StageOutcomeEntry
    s2: StageOutcomeEntry
    s3: StageOutcomeEntry
    s4: StageOutcomeEntry
    s5: StageOutcomeEntry


class SkillScore(_Model):
    """Common keys of every skill object (blueprint 4.2)."""

    score: Score | None
    n_scorable: Count
    n_unscorable: Count
    confidence: ConfidenceValue | None
    mean_response_time_ms: Count | None
    # Scored spoken answers the recogniser may have misheard (noisy, or low confidence in the
    # word); too many lower the confidence one step (config reliability). 0 for passage skills.
    n_unreliable: Count = 0


class TargetChoice(_Model):
    target: str
    chosen: str


class LetterSoundSkill(SkillScore):
    wrong_choices: list[TargetChoice]


class LetterIdSkill(SkillScore):
    wrong_taps: list[TargetChoice]


class LevelResult(_Model):
    correct: Count
    attempted: Count
    passed: bool | None


class SightWordByLevel(_Model):
    L1: LevelResult
    L2: LevelResult
    L3: LevelResult
    L4: LevelResult


class SightWordSkill(SkillScore):
    by_level: SightWordByLevel
    highest_level_passed: DecodingLevel
    self_correction_count: Count


class ConnectedTextSkill(SkillScore):
    words_read: Count
    words_correct: Count
    # null only when no passage of the stage could be scored.
    passage_id: Id | None
    passage_level_used: TextLevel | None
    self_correction_count: Count


class FluencySkill(SkillScore):
    wpm: NonNegative
    benchmark_wpm: NonNegative
    benchmark_grade: int
    wpm_ratio: NonNegative
    long_pause_count: Count
    long_pause_total_ms: Count
    mean_pause_ms: Count
    hesitation_rate_per_100_words: NonNegative
    fluency_pass: bool


class ComprehensionSkill(SkillScore):
    # Blueprint sections 5 and 6 read comprehension.n_correct and comprehension.status.
    status: ComprehensionStatusValue
    n_correct: Count


class Skills(_Model):
    """One object per skill; a skill the child never reached is null, never zero."""

    blending: SkillScore | None
    segmenting: SkillScore | None
    letter_sound: LetterSoundSkill | None
    simple_decoding: SkillScore | None
    letter_id: LetterIdSkill | None
    sight_word: SightWordSkill | None
    nonword: SkillScore | None
    connected_text: ConnectedTextSkill | None
    fluency: FluencySkill | None
    comprehension: ComprehensionSkill | None


class SkillProfileSnapshot(_Model):
    id: Id
    session_id: Id
    child_id: Id
    created_at: Timestamp
    config_version: str
    pipeline_version: str
    stages_completed: list[StageNo]
    n_unscorable_total: Count
    stage_outcomes: StageOutcomes
    skills: Skills


# --- Error profile snapshot (no blueprint yet; shape from the D2-3 task) -------------------------


class ErrorTypeCount(_Model):
    count: Count
    # count / n_opportunities; null when there were no opportunities.
    rate: NonNegative | None


class ErrorCounts(_Model):
    phonological_substitution: ErrorTypeCount
    visual_reversal: ErrorTypeCount
    whole_word_guessing: ErrorTypeCount
    hesitation: ErrorTypeCount
    repetition: ErrorTypeCount
    omission: ErrorTypeCount


class ErrorProfileSnapshot(_Model):
    id: Id
    session_id: Id
    child_id: Id
    created_at: Timestamp
    config_version: str
    counts_json: ErrorCounts
    n_opportunities: Count
    evidence_level: EvidenceLevelValue
    top_error_types: Annotated[list[ErrorTypeValue], Field(max_length=3)]


# --- Learner profile (blueprint section 3) -------------------------------------------------------


class ReadingEnvironment(_Model):
    text_complexity: TextLevel
    reading_unit_size: ReadingUnitSizeValue
    max_sentence_words: Annotated[int, Field(ge=1)]
    illustration_density: IllustrationDensityValue
    font_size_pt: Annotated[int, Field(ge=1)]
    letter_spacing: LetterSpacingValue
    activity_type: ActivityTypeValue


class LearnerProfile(_Model):
    # A. Identity and provenance
    child_id: Id
    last_session_id: Id
    last_assessed_at: Timestamp
    assessments_completed: Annotated[int, Field(ge=1)]
    config_version: str
    grade_at_assessment: int
    age_months_at_assessment: Count
    # B. Reading level decision
    reading_profile: ReadingProfileValue | None
    comprehension_status: ComprehensionStatusValue
    decoding_level: DecodingLevel
    passage_level: TextLevel
    stage_reached: StageNo
    failed_stage: Annotated[int, Field(ge=1, le=4)] | None
    assessment_outcome: AssessmentOutcomeValue
    borderline_decision: bool
    instructional_focus: list[InstructionalFocusValue]
    # C. Reading environment
    reading_environment: ReadingEnvironment
    # D. Links to the other profiles
    skill_profile_snapshot_id: Id
    error_profile_snapshot_id: Id
    error_evidence_level: EvidenceLevelValue
    top_error_types: Annotated[list[ErrorTypeValue], Field(max_length=3)]
    # E. History
    previous_reading_profile: ReadingProfileValue | None
    reading_profile_since: Timestamp
    updated_at: Timestamp


# --- Builder result ------------------------------------------------------------------------------


class AssessmentProfiles(_Model):
    """What one finished assessment produces. Not stored as one record.

    `learner_profile` is the child's current profile after this session: the new one, or the
    previous one unchanged when the session gave insufficient data (None if there was none).
    """

    skill_profile: SkillProfileSnapshot
    error_profile: ErrorProfileSnapshot
    learner_profile: LearnerProfile | None
    learner_profile_updated: bool


# --- JSON Schema export --------------------------------------------------------------------------

SchemaModels = (SkillProfileSnapshot, ErrorProfileSnapshot, LearnerProfile)


def profile_json_schema() -> dict[str, Any]:
    """JSON Schema with one definition per stored object, under `$defs`."""
    _, schema = models_json_schema(
        [(m, "serialization") for m in SchemaModels],
        title="ERIS assessment profiles",
        description=(
            "Skill profile snapshot, error profile snapshot and learner profile, per the "
            "Assessment Output Blueprint. Generated from app/assessment/profile_models.py."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}


def write_schema(path: Path = SCHEMA_PATH) -> None:
    path.write_text(json.dumps(profile_json_schema(), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    write_schema()
    print(f"wrote {SCHEMA_PATH}")
