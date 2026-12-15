"""Profile builder (D2-3): the three assessment outputs.

Turns one finished assessment (the D2-2 decision, every item result, the stage outcomes, the
passage readings and the error events) into:

* the skill profile snapshot (blueprint section 4),
* the error profile snapshot (counts and rates of the six error types, evidence level, top types),
* the learner profile (blueprint section 3), or the previous one unchanged when the session gave
  insufficient data (only a technical stop: no speech heard at all, see the state machine).

Pure logic: no database, speech model, network or clock. Speech-derived values arrive as plain
input objects; ids and timestamps are passed in by the caller. Every threshold and lookup
(confidence rule, error evidence, instructional focus, reading environment) is read from the
config (assessment_config.json, section "profile_builder").

Rules since ASM-2 and ASM-3 (ASM-4):
* Every response is scored (correct or wrong), so n_scorable counts every item, confidence is
  computed from it, and n_unscorable (per skill and in total) is always 0. A row stored before
  that rule with another status never enters a score or a count.
* A no-response answer counts in the score and in n_scorable as wrong, but adds nothing to the
  error profile: silence is not one of the six error types, so any event linked to it is dropped.
* No extra items are served, so stage_outcomes.sN.extra_items_used is always false.
The profiles describe current reading behaviour only.
"""
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction
from typing import Any

from app.assessment.profile_models import (
    AssessmentProfiles,
    ComprehensionSkill,
    ConnectedTextSkill,
    ErrorCounts,
    ErrorProfileSnapshot,
    ErrorTypeCount,
    FluencySkill,
    LearnerProfile,
    LetterIdSkill,
    LetterSoundSkill,
    LevelResult,
    ReadingEnvironment,
    SightWordByLevel,
    SightWordSkill,
    SkillProfileSnapshot,
    Skills,
    SkillScore,
    StageOutcomeEntry,
    StageOutcomes,
    TargetChoice,
)
from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    ScoreReason,
    Summary,
    counted_results,
    is_unreliable,
    summarize,
)
from app.assessment.state_machine import (
    STAGES,
    AssessmentOutcome,
    Decision,
    PassageMetrics,
    StageResult,
    StopReason,
    per_level,
    spoken_tasks,
)
from app.db.enums import ErrorType, ResponseStatus, StageOutcome

__all__ = [
    "AssessmentEvidence",
    "ChildInfo",
    "ErrorEvent",
    "PassageReading",
    "ProfileConsistencyError",
    "SessionInfo",
    "build_error_profile",
    "build_learner_profile",
    "build_profiles",
    "build_skill_profile",
    "confidence_for",
    "validate_profiles",
]

# Config skill names that differ from the blueprint's skill keys (stage1.task_skill keeps the
# D2-1 name, which scoring.skill_for_task and its tests use).
_BLUEPRINT_SKILL_KEY = {"letter_identification": "letter_id"}

# Stage that measures each skill (blueprint 4.3). A skill of a stage never reached is null.
SKILL_STAGE: Mapping[str, int] = {
    "blending": 1,
    "segmenting": 1,
    "letter_sound": 1,
    "simple_decoding": 1,
    "letter_id": 1,
    "sight_word": 2,
    "nonword": 2,
    "connected_text": 3,
    "fluency": 4,
    "comprehension": 5,
}

# D2-2 stage outcomes -> blueprint stage outcomes. A stage with no stored result is not_reached.
_OUTCOME = {
    StageOutcome.PASS: "pass",
    StageOutcome.FAIL: "fail",
    StageOutcome.INSUFFICIENT_DATA: "insufficient_data",
}
_NOT_REACHED = "not_reached"
_GATE_STAGES = STAGES[:-1]  # Stage 5 never sets failed_stage, only comprehension_status


# --- Inputs ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ChildInfo:
    child_id: str
    grade: int
    age_months: int


@dataclass(frozen=True)
class SessionInfo:
    """Ids and times the caller assigns; the builder never reads a clock."""

    session_id: str
    finished_at: datetime  # timezone-aware (UTC)
    pipeline_version: str
    skill_profile_snapshot_id: str
    error_profile_snapshot_id: str


@dataclass(frozen=True)
class PassageReading:
    """One read passage: the D2-2 metrics plus what the profiles also report."""

    metrics: PassageMetrics
    passage_id: str
    passage_level: int
    long_pause_total_ms: int = 0
    self_correction_count: int = 0
    time_to_first_speech_ms: int | None = None


@dataclass(frozen=True)
class ErrorEvent:
    """One classified reading error, linked to the answer it came from.

    An item event names the exact answer (item_id, stage_run_id, attempt_no), so an event from a
    retried attempt or an earlier Stage 1 run is never counted for the answer that replaced it.
    """

    error_type: ErrorType
    stage: int
    expected: str | None
    recognized: str | None
    confidence: float | None
    item_id: int | None = None
    passage_id: str | None = None
    stage_run_id: int | None = None
    attempt_no: int | None = None

    def __post_init__(self) -> None:
        if (self.item_id is None) == (self.passage_id is None):
            raise ValueError("an error event must name exactly one of item_id or passage_id")
        if self.item_id is not None and (self.stage_run_id is None or self.attempt_no is None):
            raise ValueError("an item error event must name its stage_run_id and attempt_no")
        object.__setattr__(self, "error_type", ErrorType(self.error_type))


@dataclass(frozen=True)
class AssessmentEvidence:
    """Everything the session recorded that the profiles are computed from."""

    results: Sequence[ItemResult] = ()
    stage_results: Mapping[int, StageResult] = field(default_factory=dict)
    stage_durations_ms: Mapping[int, int] = field(default_factory=dict)
    passages: Sequence[PassageReading] = ()
    error_events: Sequence[ErrorEvent] = ()
    # item_id -> expected answer, for the target in wrong_choices / wrong_taps.
    item_targets: Mapping[int, str] = field(default_factory=dict)
    sight_word_self_corrections: int = 0


class ProfileConsistencyError(ValueError):
    """A blueprint consistency rule (section 6) is broken."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = list(problems)
        super().__init__("profile consistency check failed: " + "; ".join(self.problems))


# --- Small helpers -----------------------------------------------------------------------------


def _round3(value: float | Fraction | None) -> float | None:
    return None if value is None else round(float(value), 3)


def _ms(value: float | None) -> int | None:
    return None if value is None else int(round(value))


def _frac(value: float | int) -> Fraction:
    return Fraction(str(value))


_CONFIDENCE_STEPS = ("low", "medium", "high")


def confidence_for(
    basis: int, score: float | None, config: Mapping[str, Any], n_unreliable: int = 0
) -> str | None:
    """Config rule on the evidence basis (items, or words read for passage skills), one step
    lower when more than reliability.max_unreliable_share of the answers were unreliable."""
    if score is None:
        return None
    rule = config["profile_builder"]["confidence_rule"]
    if basis < rule["medium_min"]:
        step = 0
    elif basis < rule["high_min"]:
        step = 1
    else:
        step = 2
    max_share = _frac(config["reliability"]["max_unreliable_share"])
    if basis and Fraction(n_unreliable, basis) > max_share:
        step = max(0, step - 1)
    return _CONFIDENCE_STEPS[step]


def _common(results: Sequence[ItemResult], config: Mapping[str, Any]) -> dict[str, Any]:
    summary = summarize(results)
    n_unreliable = sum(1 for r in counted_results(results) if is_unreliable(r, config))
    return {
        "score": _round3(summary.score),
        "n_scorable": summary.n_scorable,
        "n_unscorable": 0,  # every answer is scored
        "confidence": confidence_for(summary.n_scorable, summary.score, config, n_unreliable),
        "mean_response_time_ms": _ms(summary.mean_response_time_ms),
        "n_unreliable": n_unreliable,
    }


def _skill_key(config_name: str) -> str:
    return _BLUEPRINT_SKILL_KEY.get(config_name, config_name)


def _letter_id_task(config: Mapping[str, Any]) -> str | None:
    """The tapped letter task, or None: Stage 1 has had none since config 1.12.0 (1E removed)."""
    return next(
        (task for task, name in config["stage1"]["task_skill"].items()
         if _skill_key(name) == "letter_id"),
        None,
    )


def _wrong_answers(results: Iterable[ItemResult], targets: Mapping[int, str]) -> list[TargetChoice]:
    """Wrong answers as (target, chosen). A tapped answer's chosen is the option tapped; a spoken
    one (1C since config 1.12.0) has none, so it is what was stored as said ("(not decoded)" for
    a sound the phone model did not match), or "" when nothing was said."""
    wrong = []
    for r in results:
        if r.status is ResponseStatus.SCORED and not r.correct:
            if r.item_id not in targets:
                raise ValueError(f"item_targets has no target for item {r.item_id}")
            chosen = r.chosen_option if r.chosen_option is not None else (r.said_word or "")
            wrong.append(TargetChoice(target=targets[r.item_id], chosen=chosen))
    return wrong


def _benchmark(grade: int, config: Mapping[str, Any]) -> tuple[int, Fraction]:
    """Benchmark row for the grade; a grade outside the table uses the nearest row (as D2-2)."""
    table = {int(g): v for g, v in config["stage4"]["wpm_benchmark_by_grade"].items()}
    nearest = min(table, key=lambda g: (abs(g - grade), g))
    return nearest, _frac(table[nearest])


def _usable(passages: Iterable[PassageReading]) -> list[PassageReading]:
    return [p for p in passages if p.metrics.usable]


def _stage3_passages(evidence: AssessmentEvidence) -> list[PassageReading]:
    """The passages Stage 3 decided on: every passage read (no extra passages since ASM-3)."""
    return list(evidence.passages)


# --- Error events ------------------------------------------------------------------------------


def _counted_events(
    evidence: AssessmentEvidence, counted: Sequence[ItemResult], config: Mapping[str, Any]
) -> list[ErrorEvent]:
    """Events that count: confident enough, and from the answer that counts for its item (a
    scored one: same run and attempt, see counted_results) or from a usable passage. An answer
    with no response, or a passage with no speech, produces none: silence is not an error type."""
    min_conf = config["profile_builder"]["error_profile"]["min_event_confidence"]
    scored = {
        (r.stage_no, r.item_id, r.stage_run_id, r.attempt_no)
        for r in counted
        if r.status is ResponseStatus.SCORED and r.reason is not ScoreReason.NO_RESPONSE
    }
    usable_passages = {
        p.passage_id for p in _usable(evidence.passages) if not p.metrics.no_speech
    }
    kept = []
    for e in evidence.error_events:
        if e.confidence is None or e.confidence < min_conf:
            continue
        answer = (e.stage, e.item_id, e.stage_run_id, e.attempt_no)
        if e.item_id is not None and answer not in scored:
            continue
        if e.passage_id is not None and e.passage_id not in usable_passages:
            continue
        kept.append(e)
    return kept


def _reversal_taps(counted: Sequence[ItemResult], evidence: AssessmentEvidence, config) -> int:
    """Wrong letter taps (1E) between letters of one reversal group count as visual reversals."""
    groups = [{x.lower() for x in g} for g in config["error_signals"]["reversal_groups"]]
    task = _letter_id_task(config)
    if task is None:
        return 0
    taps = [r for r in counted if r.stage_no == 1 and r.task_code == task]
    n = 0
    for wrong in _wrong_answers(taps, evidence.item_targets):
        target, chosen = wrong.target.lower(), wrong.chosen.lower()
        if target != chosen and any(target in g and chosen in g for g in groups):
            n += 1
    return n


# --- Skill profile -----------------------------------------------------------------------------


def _no_speech(evidence: AssessmentEvidence, stage: int) -> bool:
    """The stage stopped because no speech was heard (a microphone problem): its spoken answers
    say nothing about reading, so the skills built from them are left empty (null)."""
    r = evidence.stage_results.get(stage)
    return r is not None and r.stop_reason is StopReason.NO_SPEECH


def _stage_outcomes(evidence: AssessmentEvidence) -> StageOutcomes:
    entries = {}
    for s in STAGES:
        r = evidence.stage_results.get(s)
        if r is None:
            entries[f"s{s}"] = StageOutcomeEntry(
                outcome=_NOT_REACHED, score=None, extra_items_used=False, duration_ms=None
            )
            continue
        if r.outcome not in _OUTCOME:
            raise ValueError(f"stage {s} has an outcome the blueprint does not allow: {r.outcome}")
        entries[f"s{s}"] = StageOutcomeEntry(
            outcome=_OUTCOME[r.outcome],
            score=_round3(r.score),
            extra_items_used=False,  # no extra items are served since ASM-3
            duration_ms=evidence.stage_durations_ms.get(s),
        )
    return StageOutcomes(**entries)


def _stage1_skills(counted, evidence, config) -> dict[str, Any]:
    c1 = config["stage1"]
    reached = 1 in evidence.stage_results
    silent = spoken_tasks(config) if _no_speech(evidence, 1) else set()
    # A Stage 1 skill no task measures stays null: letter_id since 1E was removed (config
    # 1.12.0). It keeps its place in the profile, so earlier assessments still read the same.
    skills: dict[str, Any] = {k: None for k, stage in SKILL_STAGE.items() if stage == 1}
    for task in c1["task_order"]:
        key = _skill_key(c1["task_skill"][task])
        results = [r for r in counted if r.stage_no == 1 and r.task_code == task]
        if not reached or not results or task in silent:
            skills[key] = None
            continue
        common = _common(results, config)
        if key == "letter_sound":
            wrong = _wrong_answers(results, evidence.item_targets)
            skills[key] = LetterSoundSkill(**common, wrong_choices=wrong)
        elif key == "letter_id":
            wrong = _wrong_answers(results, evidence.item_targets)
            skills[key] = LetterIdSkill(**common, wrong_taps=wrong)
        else:
            skills[key] = SkillScore(**common)
    return skills


def _level_passed(s: Summary, c2: Mapping[str, Any], level: int) -> bool | None:
    """D2-2's level rule: passed at level_pass_min_correct, failed once too many words are wrong
    for that, otherwise undecided (None), as when unscorable words leave it open or the level
    was not attempted."""
    need = per_level(c2["level_pass_min_correct"], level)
    if s.n_correct >= need:
        return True
    if s.n_scorable - s.n_correct > per_level(c2["words_per_level"], level) - need:
        return False
    return None


def _sight_word(counted, evidence, config) -> SightWordSkill | None:
    c2 = config["stage2"]
    level_task = {int(level): task for level, task in c2["level_task"].items()}
    # The ladder words, as in the Stage 2 score (check-again extras are nonwords only).
    ladder = [
        r
        for r in counted
        if r.stage_no == 2 and r.task_code in level_task.values() and r.pool is not ItemPool.EXTRA
    ]
    if 2 not in evidence.stage_results or not ladder or _no_speech(evidence, 2):
        return None
    by_level, highest, climbing = {}, 0, True
    for level in c2["levels"]:
        s = summarize(r for r in ladder if r.task_code == level_task[level])
        passed = _level_passed(s, c2, level)
        by_level[f"L{level}"] = LevelResult(
            correct=s.n_correct, attempted=s.n_scorable, passed=passed
        )
        # The ladder stops at the first level not passed, as in D2-2.
        climbing = climbing and passed is True
        if climbing:
            highest = level
    return SightWordSkill(
        **_common(ladder, config),
        by_level=SightWordByLevel(**by_level),
        highest_level_passed=highest,
        self_correction_count=evidence.sight_word_self_corrections,
    )


def _nonword(counted, evidence, config) -> SkillScore | None:
    task = config["stage2"]["nonword_task"]
    results = [r for r in counted if r.stage_no == 2 and r.task_code == task]
    if 2 not in evidence.stage_results or not results or _no_speech(evidence, 2):
        return None
    return SkillScore(**_common(results, config))


def _connected_text(evidence, config) -> ConnectedTextSkill | None:
    passages = _stage3_passages(evidence)
    if 3 not in evidence.stage_results or not passages or _no_speech(evidence, 3):
        return None
    usable = _usable(passages)
    words_read = sum(p.metrics.words_total for p in usable)
    words_correct = sum(p.metrics.words_correct for p in usable)
    score = Fraction(words_correct, words_read) if words_read else None
    times = [p.time_to_first_speech_ms for p in usable if p.time_to_first_speech_ms is not None]
    first = usable[0] if usable else None
    return ConnectedTextSkill(
        score=_round3(score),
        n_scorable=words_read,
        n_unscorable=0,
        confidence=confidence_for(words_read, score, config),
        mean_response_time_ms=_ms(sum(times) / len(times)) if times else None,
        words_read=words_read,
        words_correct=words_correct,
        passage_id=first.passage_id if first else None,
        passage_level_used=first.passage_level if first else None,
        self_correction_count=sum(p.self_correction_count for p in usable),
    )


def _fluency(evidence, child, events, config) -> FluencySkill | None:
    """Computed from every usable passage, as the Stage 4 gate is (no extra task)."""
    usable = _usable(evidence.passages)
    if 4 not in evidence.stage_results or not usable:
        return None
    words = sum(p.metrics.words_total for p in usable)
    wpm = sum(_frac(p.metrics.wpm) * p.metrics.words_total for p in usable) / words
    grade, benchmark = _benchmark(child.grade, config)
    ratio = wpm / benchmark
    score = min(ratio, 1)
    pauses = sum(p.metrics.long_pauses for p in usable)
    pause_ms = sum(p.long_pause_total_ms for p in usable)
    ids = {p.passage_id for p in usable}
    # Same hesitation events as the error profile; no new detection.
    hesitations = sum(
        1 for e in events if e.error_type is ErrorType.HESITATION and e.passage_id in ids
    )
    return FluencySkill(
        score=_round3(score),
        n_scorable=words,
        n_unscorable=0,
        confidence=confidence_for(words, score, config),
        mean_response_time_ms=None,
        wpm=round(float(wpm), 1),
        benchmark_wpm=float(benchmark),
        benchmark_grade=grade,
        wpm_ratio=_round3(ratio),
        long_pause_count=pauses,
        long_pause_total_ms=pause_ms,
        mean_pause_ms=int(round(pause_ms / pauses)) if pauses else 0,
        hesitation_rate_per_100_words=round(hesitations * 100 / words, 1),
        fluency_pass=evidence.stage_results[4].outcome is StageOutcome.PASS,
    )


def _comprehension(counted, evidence, decision, config) -> ComprehensionSkill | None:
    results = [r for r in counted if r.stage_no == 5]
    if 5 not in evidence.stage_results or not results:
        return None
    return ComprehensionSkill(
        **_common(results, config),
        status=str(decision.comprehension_status),
        n_correct=summarize(results).n_correct,
    )


def build_skill_profile(
    decision: Decision,
    evidence: AssessmentEvidence,
    child: ChildInfo,
    session: SessionInfo,
    config: Mapping[str, Any],
) -> SkillProfileSnapshot:
    counted = counted_results(evidence.results)
    events = _counted_events(evidence, counted, config)
    skills = Skills(
        **_stage1_skills(counted, evidence, config),
        sight_word=_sight_word(counted, evidence, config),
        nonword=_nonword(counted, evidence, config),
        connected_text=_connected_text(evidence, config),
        fluency=_fluency(evidence, child, events, config),
        comprehension=_comprehension(counted, evidence, decision, config),
    )
    completed = [
        s
        for s in STAGES
        if s in evidence.stage_results
        and evidence.stage_results[s].outcome in (StageOutcome.PASS, StageOutcome.FAIL)
    ]
    return SkillProfileSnapshot(
        id=session.skill_profile_snapshot_id,
        session_id=session.session_id,
        child_id=child.child_id,
        created_at=session.finished_at,
        config_version=config["config_version"],
        pipeline_version=session.pipeline_version,
        stages_completed=completed,
        n_unscorable_total=0,  # every answer is scored
        stage_outcomes=_stage_outcomes(evidence),
        skills=skills,
    )


# --- Error profile -----------------------------------------------------------------------------


def _evidence_level(decision: Decision, n_opportunities: int, n_events: int, config) -> str:
    ep = config["profile_builder"]["error_profile"]
    early_exit = decision.failed_stage is not None and (
        decision.failed_stage <= ep["low_if_failed_stage_at_most"]
    )
    if decision.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA or early_exit:
        return "low"
    if n_opportunities >= ep["high_min_opportunities"] and n_events >= ep["high_min_events"]:
        return "high"
    if n_opportunities >= ep["medium_min_opportunities"] and n_events >= ep["medium_min_events"]:
        return "medium"
    return "low"


def build_error_profile(
    decision: Decision,
    evidence: AssessmentEvidence,
    child: ChildInfo,
    session: SessionInfo,
    config: Mapping[str, Any],
) -> ErrorProfileSnapshot:
    ep = config["profile_builder"]["error_profile"]
    counted = counted_results(evidence.results)
    counts = Counter(e.error_type for e in _counted_events(evidence, counted, config))
    counts[ErrorType.VISUAL_REVERSAL] += _reversal_taps(counted, evidence, config)

    n_opportunities = sum(
        1
        for r in counted
        if r.status is ResponseStatus.SCORED and r.task_code in ep["opportunity_tasks"]
    ) + sum(p.metrics.words_total for p in _usable(evidence.passages))

    def entry(t: ErrorType) -> ErrorTypeCount:
        rate = _round3(Fraction(counts[t], n_opportunities)) if n_opportunities else None
        return ErrorTypeCount(count=counts[t], rate=rate)

    order = list(ErrorType)  # ties keep the blueprint's error-type order
    top = sorted((t for t in order if counts[t] > 0), key=lambda t: (-counts[t], order.index(t)))
    return ErrorProfileSnapshot(
        id=session.error_profile_snapshot_id,
        session_id=session.session_id,
        child_id=child.child_id,
        created_at=session.finished_at,
        config_version=config["config_version"],
        counts_json=ErrorCounts(**{t.value: entry(t) for t in order}),
        n_opportunities=n_opportunities,
        evidence_level=_evidence_level(decision, n_opportunities, counts.total(), config),
        top_error_types=[t.value for t in top[: ep["max_top_error_types"]]],
    )


# --- Learner profile ---------------------------------------------------------------------------


def _instructional_focus(decision: Decision, config) -> list[str]:
    table = config["profile_builder"]["instructional_focus"]
    key = f"{decision.reading_profile}.{decision.comprehension_status}"
    focus = table.get(key, table.get(str(decision.reading_profile)))
    if focus is None:
        raise ValueError(f"profile_builder.instructional_focus has no entry for {key}")
    return list(focus)


def build_learner_profile(
    decision: Decision,
    child: ChildInfo,
    session: SessionInfo,
    error_profile: ErrorProfileSnapshot,
    config: Mapping[str, Any],
    previous: LearnerProfile | None = None,
) -> LearnerProfile | None:
    """The child's profile after this session.

    insufficient_data keeps the previous profile unchanged (None if there was none), so
    last_session_id does not move. Otherwise the history follows the level: an unchanged level
    keeps previous_reading_profile and reading_profile_since; a new level records the old one.
    """
    if previous is not None and previous.child_id != child.child_id:
        raise ValueError("the previous learner profile belongs to another child")
    if decision.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA:
        return previous

    level = decision.reading_profile
    if previous is None:
        before, since, completed = None, session.finished_at, 1
    elif previous.reading_profile == level:
        before = previous.previous_reading_profile
        since = previous.reading_profile_since
        completed = previous.assessments_completed + 1
    else:
        before = previous.reading_profile
        since = session.finished_at
        completed = previous.assessments_completed + 1

    environment = config["profile_builder"]["reading_environment"][level]
    return LearnerProfile(
        child_id=child.child_id,
        last_session_id=session.session_id,
        last_assessed_at=session.finished_at,
        assessments_completed=completed,
        config_version=config["config_version"],
        grade_at_assessment=child.grade,
        age_months_at_assessment=child.age_months,
        reading_profile=level,
        comprehension_status=str(decision.comprehension_status),
        decoding_level=decision.decoding_level,
        passage_level=decision.passage_level,
        stage_reached=decision.stage_reached,
        failed_stage=decision.failed_stage,
        assessment_outcome=str(decision.assessment_outcome),
        borderline_decision=decision.borderline_decision,
        instructional_focus=_instructional_focus(decision, config),
        reading_environment=ReadingEnvironment(
            text_complexity=decision.passage_level, **environment
        ),
        skill_profile_snapshot_id=session.skill_profile_snapshot_id,
        error_profile_snapshot_id=session.error_profile_snapshot_id,
        error_evidence_level=error_profile.evidence_level,
        top_error_types=list(error_profile.top_error_types),
        previous_reading_profile=before,
        reading_profile_since=since,
        updated_at=session.finished_at,
    )


# --- Entry point -------------------------------------------------------------------------------


def build_profiles(
    decision: Decision,
    evidence: AssessmentEvidence,
    child: ChildInfo,
    session: SessionInfo,
    config: Mapping[str, Any],
    previous: LearnerProfile | None = None,
) -> AssessmentProfiles:
    """Build all three outputs for one finished session and check them (validate_profiles)."""
    skill = build_skill_profile(decision, evidence, child, session, config)
    error = build_error_profile(decision, evidence, child, session, config)
    learner = build_learner_profile(decision, child, session, error, config, previous)
    profiles = AssessmentProfiles(
        skill_profile=skill,
        error_profile=error,
        learner_profile=learner,
        learner_profile_updated=decision.assessment_outcome
        is not AssessmentOutcome.INSUFFICIENT_DATA,
    )
    validate_profiles(profiles, config)
    return profiles


# --- Consistency rules (blueprint section 6) ---------------------------------------------------


def _same(a: float | None, b: float | None) -> bool:
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, abs_tol=1e-9)


def _check_skills(s: SkillProfileSnapshot, outcomes: Mapping[int, str], config, problems):
    skills = s.skills
    for name, stage in SKILL_STAGE.items():
        obj = getattr(skills, name)
        if obj is None:
            continue
        if outcomes[stage] == _NOT_REACHED:
            problems.append(f"skills.{name} must be null: stage {stage} was not reached")
        if obj.score is not None and not 0.0 <= obj.score <= 1.0:
            problems.append(f"skills.{name}.score is outside 0.0-1.0")
        if obj.score is None and obj.confidence is not None:
            problems.append(f"skills.{name} has a confidence but no score")
        if obj.n_unscorable != 0:
            problems.append(f"skills.{name}.n_unscorable must be 0: every answer is scored")
        basis = obj.n_scorable
        if obj.confidence != confidence_for(basis, obj.score, config, obj.n_unreliable):
            problems.append(f"skills.{name}.confidence does not follow the confidence rule")
    for stage, name in ((2, "sight_word"), (3, "connected_text"), (4, "fluency")):
        obj = getattr(skills, name)
        # A stage ended by a technical stop (insufficient_data) has no stage score.
        if outcomes[stage] not in ("pass", "fail"):
            continue
        stage_score = getattr(s.stage_outcomes, f"s{stage}").score
        if obj is not None and not _same(obj.score, stage_score):
            problems.append(f"skills.{name}.score must equal stage_outcomes.s{stage}.score")
    if skills.fluency is not None and skills.fluency.fluency_pass != (outcomes[4] == "pass"):
        problems.append("skills.fluency.fluency_pass must match stage_outcomes.s4.outcome")


def _check_stages(s: SkillProfileSnapshot, outcomes: Mapping[int, str], problems):
    reached = [n for n in STAGES if outcomes[n] != _NOT_REACHED]
    if reached != list(range(1, len(reached) + 1)):
        problems.append("stages must be reached in order, starting with stage 1")
    stop = next((n for n in _GATE_STAGES if outcomes[n] in ("fail", "insufficient_data")), None)
    if stop is not None and any(outcomes[n] != _NOT_REACHED for n in STAGES if n > stop):
        problems.append(f"no stage after stage {stop} may be reached once its gate was not passed")
    for n in STAGES:
        entry = getattr(s.stage_outcomes, f"s{n}")
        if entry.score is not None and not 0.0 <= entry.score <= 1.0:
            problems.append(f"stage_outcomes.s{n}.score is outside 0.0-1.0")
        if entry.outcome == _NOT_REACHED and entry.score is not None:
            problems.append(f"stage_outcomes.s{n} is not_reached but has a score")
        if entry.extra_items_used:
            problems.append(f"stage_outcomes.s{n}.extra_items_used must be false: none are served")
    if s.n_unscorable_total != 0:
        problems.append("n_unscorable_total must be 0: every answer is scored")
    completed = [n for n in STAGES if outcomes[n] in ("pass", "fail")]
    if s.stages_completed != completed:
        problems.append("stages_completed must list the stages with outcome pass or fail")


def _check_error_profile(s: SkillProfileSnapshot, e: ErrorProfileSnapshot, config, problems):
    if (e.session_id, e.child_id) != (s.session_id, s.child_id):
        problems.append("the error and skill profiles must belong to the same session and child")
    counts = {t: getattr(e.counts_json, t).count for t in type(e.counts_json).model_fields}
    top = e.top_error_types
    limit = config["profile_builder"]["error_profile"]["max_top_error_types"]
    if len(top) > limit or len(set(top)) != len(top):
        problems.append("top_error_types must hold distinct types, at most the configured number")
    if any(counts[t] == 0 for t in top):
        problems.append("top_error_types may only list types that were counted")
    if [counts[t] for t in top] != sorted((counts[t] for t in top), reverse=True):
        problems.append("top_error_types must be ordered by count")


def _check_learner(
    lp: LearnerProfile,
    s: SkillProfileSnapshot,
    e: ErrorProfileSnapshot,
    outcomes: Mapping[int, str],
    config,
    problems,
):
    c5 = config["stage5"]
    owns_comprehension = {c5["status_good"], c5["status_needs_support"]}
    skills = s.skills

    # Linking
    if lp.last_session_id != s.session_id or lp.child_id != s.child_id:
        problems.append("the learner profile must point to this session and child")
    if lp.skill_profile_snapshot_id != s.id or lp.error_profile_snapshot_id != e.id:
        problems.append("the learner profile must link the snapshots of its last session")
    if lp.config_version != s.config_version:
        problems.append("config_version must match between the learner and skill profiles")
    if lp.reading_profile is None:
        problems.append("reading_profile may only be null when the outcome is insufficient_data")

    # Stage 1 fail
    if lp.reading_profile == config["stage1"]["reading_profile_on_fail"]:
        later_skills = [n for n, st in SKILL_STAGE.items() if st > 1 and getattr(skills, n)]
        level_on_fail = config["stage1"]["decoding_level_on_fail"]
        if (lp.stage_reached, lp.failed_stage, lp.decoding_level) != (1, 1, level_on_fail):
            problems.append(
                f"{lp.reading_profile} requires stage_reached 1, failed_stage 1 and "
                f"decoding_level {level_on_fail}"
            )
        if lp.comprehension_status != c5["status_not_assessed"] or later_skills:
            problems.append(
                f"{lp.reading_profile} requires comprehension not_assessed and null skills for "
                "stages 2-5"
            )

    # Independent reader (and only the independent reader) carries a comprehension value. Stage 5
    # (taps only) is always decided, so it is always good or needs_support.
    if lp.reading_profile == config["stage4"]["reading_profile_on_pass"]:
        if lp.failed_stage is not None or lp.stage_reached != 5:
            problems.append(f"{lp.reading_profile} requires failed_stage null and stage_reached 5")
        if lp.comprehension_status not in owns_comprehension:
            problems.append(
                f"{lp.reading_profile} has comprehension_status {lp.comprehension_status}, "
                f"expected one of {sorted(owns_comprehension)}"
            )
    elif lp.comprehension_status != c5["status_not_assessed"]:
        problems.append("only independent_reader may have comprehension good or needs_support")

    # Stage bookkeeping
    reached = [n for n in STAGES if outcomes[n] != _NOT_REACHED]
    if lp.stage_reached != max(reached, default=0):
        problems.append("stage_reached must equal the highest stage that was reached")
    first_fail = next((n for n in _GATE_STAGES if outcomes[n] == "fail"), None)
    if lp.failed_stage != first_fail:
        problems.append("failed_stage must equal the first stage with outcome fail")
    if lp.failed_stage is not None:
        expected = config[f"stage{lp.failed_stage}"]["reading_profile_on_fail"]
        outcome = "stopped_at_gate"
    else:
        expected = config["stage4"]["reading_profile_on_pass"]
        outcome = "completed"
    if lp.reading_profile != expected or lp.assessment_outcome != outcome:
        problems.append(
            f"failed_stage {lp.failed_stage} requires reading_profile {expected} and "
            f"assessment_outcome {outcome}"
        )

    # Copied values must match
    highest = skills.sight_word.highest_level_passed if skills.sight_word else 0
    if lp.decoding_level != highest:
        problems.append("skills.sight_word.highest_level_passed must equal decoding_level")
    if lp.passage_level != max(lp.decoding_level, config["stage2"]["levels"][0]):
        problems.append("passage_level must follow decoding_level")
    comprehension = skills.comprehension.status if skills.comprehension else None
    if lp.comprehension_status != (comprehension or c5["status_not_assessed"]):
        problems.append("skills.comprehension.status must equal comprehension_status")
    if lp.reading_environment.text_complexity != lp.passage_level:
        problems.append("reading_environment.text_complexity must equal passage_level")
    if lp.error_evidence_level != e.evidence_level or lp.top_error_types != e.top_error_types:
        problems.append("error_evidence_level and top_error_types must copy the error profile")

    # History
    before = lp.previous_reading_profile
    if before is not None and before == lp.reading_profile:
        problems.append("previous_reading_profile must be the level before the latest change")
    if lp.reading_profile_since > lp.last_assessed_at:
        problems.append("reading_profile_since cannot be after last_assessed_at")


def validate_profiles(profiles: AssessmentProfiles, config: Mapping[str, Any]) -> None:
    """Raise ProfileConsistencyError listing every broken blueprint section 6 rule."""
    s, e, lp = profiles.skill_profile, profiles.error_profile, profiles.learner_profile
    outcomes = {n: getattr(s.stage_outcomes, f"s{n}").outcome for n in STAGES}
    problems: list[str] = []
    _check_stages(s, outcomes, problems)
    _check_skills(s, outcomes, config, problems)
    _check_error_profile(s, e, config, problems)

    # insufficient_data now comes only from a technical stop (no speech heard at all; ASM-2).
    # Stage 5 (taps only) never gives it.
    if outcomes[5] == "insufficient_data":
        problems.append("stage 5 is always decided: insufficient_data is not allowed there")
    insufficient = any(outcomes[n] == "insufficient_data" for n in _GATE_STAGES)
    if insufficient:
        # The previous profile is kept as it was: last_session_id does not move.
        moved = lp is not None and lp.last_session_id == s.session_id
        if profiles.learner_profile_updated or moved:
            problems.append("insufficient_data must leave the previous learner profile unchanged")
    elif lp is None or not profiles.learner_profile_updated:
        problems.append("a decided assessment must produce an updated learner profile")
    else:
        _check_learner(lp, s, e, outcomes, config, problems)

    if problems:
        raise ProfileConsistencyError(problems)
