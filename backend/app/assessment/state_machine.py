"""Stage state machine for the adaptive reading assessment (D2-2, ASM-3).

Pure decision logic: no database, speech model, network or clock. The service layer loads an
`AssessmentState`, calls `next_action(state, config)`, does what the returned `Action` says
(fetch items, record a stage result, save the profile) and calls again. The same state always
gives the same action.

Every number (pass marks, margins, counts, benchmarks) is read from the config passed in
(assessment_config.json). The only literals in this file are the stage numbers.

Each stage serves a fixed set of items, the counts in config, and is then decided from those
answers alone. Nothing extra is served: no check-again items, no replacements, no repeated
stage. A score within `borderline_margin` of a pass mark (either side, edges included) takes
the lower level, and the decision is flagged `borderline_decision`. How long a stage took is
recorded by the caller but never ends a stage.

How the caller drives it
------------------------
* The mic check runs once, before Stage 1, outside this machine (the service does it, ASM-9).
* Item results are the D2-1 `ItemResult` (app.assessment.scoring). Every answer is scored
  (correct or wrong; no response is wrong), so an item is never served again. Pass every stored
  result of the session; `counted_results` picks the one that counts for each item.
* `ServeItems`: fetch that many unused items from the content bank, present them, and add one
  `ItemResult` per item (the Stage 3 passage adds a `PassageMetrics` instead).
* `StageComplete`: store the stage outcome in `state.stage_results`, then call again.
* `Finish`: store the decision. Nothing more is served.

No speech at all is a technical problem, not a reading result
---------------------------------------------------------------
A silent mic check, or a stage in which not one spoken answer had any speech (Stage 1 and 2
words, Stage 3 passages), most likely means the microphone did not work: a muted tab, a denied
permission, a broken device. Such a stage ends as `insufficient_data` with a `reason`
(`StopReason`), so the session places nobody and the learner profile is left as it was. Each
rule can be switched off in config (technical_stop). Tap answers are not speech, so they do not
count either way.

Results describe reading-support needs only; they are not a clinical assessment.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import Any

from app.assessment.scoring import (
    ItemPool,
    ItemResult,
    ScoreReason,
    Summary,
    counted_results,
    summarize,
)
from app.db.enums import ResponseStatus, StageOutcome

STAGE_1, STAGE_2, STAGE_3, STAGE_4, STAGE_5 = 1, 2, 3, 4, 5
STAGES = (STAGE_1, STAGE_2, STAGE_3, STAGE_4, STAGE_5)

LOWER_LEVEL = "lower_level"


class AssessmentOutcome(StrEnum):
    COMPLETED = "completed"  # all five stages were run
    STOPPED_AT_GATE = (
        "stopped_at_gate"  # a stage from 1 to 4 was not passed; later stages not served
    )
    # Only when no speech was heard at all (a technical stop, see StopReason): every answer is
    # scored and every stage with speech is decided.
    INSUFFICIENT_DATA = "insufficient_data"


class StopReason(StrEnum):
    """Why a stage ended without a result: the microphone most likely did not work."""

    SILENT_MIC_CHECK = "silent_mic_check"  # no speech at all in the mic check
    NO_SPEECH = "no_speech"  # no speech in any spoken answer of the stage


# ---------------------------------------------------------------- state (input)


@dataclass(frozen=True)
class PassageMetrics:
    """What the speech pipeline reports for one read passage (Stages 3 and 4 share it)."""

    words_total: int
    words_correct: int
    wpm: float  # words read correctly per minute
    long_pauses: int
    status: ResponseStatus = ResponseStatus.SCORED
    no_speech: bool = False  # nothing was heard (every word counts as not read)

    def __post_init__(self) -> None:
        if self.status is ResponseStatus.SCORED and not 0 <= self.words_correct <= self.words_total:
            raise ValueError("words_correct must be between 0 and words_total")

    @property
    def usable(self) -> bool:
        return self.status is ResponseStatus.SCORED and self.words_total > 0


@dataclass(frozen=True)
class StageResult:
    """A stage outcome the caller stored after a `StageComplete` action."""

    outcome: StageOutcome
    score: float | None = None
    borderline: bool = False  # the score was inside the band, so the lower level was taken
    stop_reason: StopReason | None = None  # set only on insufficient_data from no speech


@dataclass(frozen=True)
class AssessmentState:
    grade: int
    results: tuple[ItemResult, ...] = ()
    passages: tuple[PassageMetrics, ...] = ()
    stage_results: Mapping[int, StageResult] = field(default_factory=dict)
    # The mic check before Stage 1: True = speech heard, False = nothing heard, None = no mic
    # check answered yet (or none in this run).
    mic_check_heard: bool | None = None

    @property
    def current_stage(self) -> int | None:
        """First stage without a stored outcome (None once all five are stored)."""
        return next((s for s in STAGES if s not in self.stage_results), None)

    def results_for(self, stage: int, task_code: str | None = None) -> list[ItemResult]:
        """The counted result of each planned item (an item never counts twice). Items stored
        from an older extra or spare pool are left out: every stage is decided on its planned
        items only."""
        return [
            r
            for r in counted_results(self.results)
            if r.stage_no == stage
            and (task_code is None or r.task_code == task_code)
            and r.pool is ItemPool.CORE
        ]


# --------------------------------------------------------------- actions (output)


@dataclass(frozen=True)
class ServeItems:
    task_code: str
    count: int
    level: int | None = None  # passage / question level, when the task has one


@dataclass(frozen=True)
class StageComplete:
    stage: int
    outcome: StageOutcome
    score: float | None = None
    borderline: bool = False
    detail: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    """Final result; field names match the learner profile."""

    reading_profile: str | None  # None only when assessment_outcome is insufficient_data
    comprehension_status: str  # good, needs_support or not_assessed
    decoding_level: int  # 0 = no Stage 2 level passed or Stage 2 not reached
    passage_level: int  # at least the first level
    stage_reached: int
    failed_stage: int | None
    assessment_outcome: AssessmentOutcome
    borderline_decision: bool  # a stage score was inside the band and took the lower level
    # Why the session placed nobody when no speech was heard (insufficient_data only).
    stop_reason: StopReason | None = None


@dataclass(frozen=True)
class Finish:
    decision: Decision


Action = ServeItems | StageComplete | Finish


# ------------------------------------------------------------------ shared helpers


def _frac(value: float | int | str) -> Fraction:
    """Exact decimal value, so a score exactly on a pass mark is never lost to float error."""
    return Fraction(str(value))


def per_level(value: int | Mapping[str, int], level: int) -> int:
    """A Stage 2 count given once for every level (3) or level by level ({"1": 1, "4": 2})."""
    return int(value[str(level)]) if isinstance(value, Mapping) else int(value)


def check_config(cfg: Mapping[str, Any]) -> None:
    """Reject settings this machine does not implement, instead of silently ignoring them."""
    if cfg["borderline"]["resolve_by"] != LOWER_LEVEL:
        raise ValueError(f"borderline.resolve_by must be {LOWER_LEVEL!r}")
    if not cfg["stage2"]["stop_at_first_failed_level"]:
        raise ValueError("stage2.stop_at_first_failed_level=false is not supported")
    if cfg["stage3"]["passage_level_source"] != "decoding_level":
        raise ValueError("stage3.passage_level_source must be 'decoding_level'")
    if cfg["stage4"]["grade_outside_table"] != "use_nearest":
        raise ValueError("stage4.grade_outside_table must be 'use_nearest'")


def _gate(score: Fraction, mark: Fraction, margin: Fraction) -> tuple[bool, bool]:
    """Decide one pass mark. Returns (passed, in_band).

    A score within `margin` of the pass mark (either side, edges included) is in the band and
    takes the lower level (borderline.resolve_by = lower_level): it is not passed. Outside the
    band the score is compared with the mark. A margin of zero means the stage has no band.
    """
    if margin > 0 and abs(score - mark) <= margin:
        return False, True
    return score >= mark, False


def _accuracy(summary: Summary) -> Fraction:
    """Exact correct / scored (`Summary.score` is a float, too coarse for the band edges).
    Nothing scored (only rows stored before every answer was scored) counts as 0."""
    return Fraction(summary.n_correct, summary.n_scorable) if summary.n_scorable else Fraction(0)


def _done(
    stage: int, passed: bool, score: Fraction, borderline: bool, **detail: Any
) -> StageComplete:
    return StageComplete(
        stage,
        StageOutcome.PASS if passed else StageOutcome.FAIL,
        float(score),
        borderline,
        detail,
    )


def _insufficient(stage: int, reason: StopReason) -> StageComplete:
    """A stage ended by a technical stop: no score, no placement."""
    detail = {"reason": reason.value}
    return StageComplete(stage, StageOutcome.INSUFFICIENT_DATA, None, False, detail)


# ------------------------------------------------------------------ technical stop


def spoken_tasks(cfg: Mapping[str, Any]) -> set[str]:
    """Item tasks answered by speech: Stage 1 per stage1.task_response_type, all of Stage 2."""
    stage1 = {t for t, kind in cfg["stage1"]["task_response_type"].items() if kind == "speech"}
    c2 = cfg["stage2"]
    return stage1 | set(c2["level_task"].values()) | {c2["nonword_task"]}


def _no_speech_in_stage(state: AssessmentState, stage: int, cfg: Mapping[str, Any]) -> bool:
    """True when the stage had spoken answers and not one of them had any speech."""
    if stage == STAGE_3:
        return bool(state.passages) and all(p.no_speech for p in state.passages)
    spoken = spoken_tasks(cfg)
    answers = [
        r
        for r in state.results_for(stage)
        if r.task_code in spoken and r.status is ResponseStatus.SCORED
    ]
    return bool(answers) and all(r.reason is ScoreReason.NO_RESPONSE for r in answers)


def _technical_stop(
    state: AssessmentState, stage: int, action: Action, cfg: Mapping[str, Any]
) -> Action:
    """Turn a stage outcome reached without any speech into insufficient_data (see the module
    docstring). Anything else passes through unchanged."""
    if not isinstance(action, StageComplete) or action.outcome is StageOutcome.INSUFFICIENT_DATA:
        return action
    if not cfg["technical_stop"]["stop_on_stage_without_speech"]:
        return action
    if not _no_speech_in_stage(state, stage, cfg):
        return action
    return _insufficient(stage, StopReason.NO_SPEECH)


# ------------------------------------------------------------------------- stage 1


def _stage1(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage1"]
    if state.mic_check_heard is False and cfg["technical_stop"]["stop_on_silent_mic_check"]:
        return _insufficient(STAGE_1, StopReason.SILENT_MIC_CHECK)
    for task in c["task_order"]:
        missing = c["item_counts"][task] - len(state.results_for(STAGE_1, task))
        if missing > 0:
            return ServeItems(task, missing)
    score = _accuracy(summarize(state.results_for(STAGE_1)))
    passed, in_band = _gate(score, _frac(c["pass_threshold"]), _frac(c["borderline_margin"]))
    return _done(STAGE_1, passed, score, in_band)


# ------------------------------------------------------------------------- stage 2


@dataclass(frozen=True)
class _Ladder:
    highest_passed: int
    failed_level: int | None
    pending: Action | None


def _walk_ladder(state: AssessmentState, c: Mapping[str, Any]) -> _Ladder:
    """Climb the levels. Every word is scored, so once a level's words are all served the level
    is passed (enough correct) or failed; the first failed level ends the climb."""
    highest = 0
    for level in c["levels"]:
        task = c["level_task"][str(level)]
        words = state.results_for(STAGE_2, task)
        wanted = per_level(c["words_per_level"], level)
        if len(words) < wanted:
            return _Ladder(highest, None, ServeItems(task, wanted - len(words), level))
        if summarize(words).n_correct < per_level(c["level_pass_min_correct"], level):
            return _Ladder(highest, level, None)
        highest = level
    return _Ladder(highest, None, None)


def _stage2(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage2"]
    ladder = _walk_ladder(state, c)
    if ladder.pending:
        return ladder.pending
    ladder_words = summarize(
        r for r in state.results_for(STAGE_2) if r.task_code in c["level_task"].values()
    )
    detail = {"decoding_level": ladder.highest_passed}
    ladder_ok = ladder.highest_passed >= c["pass_requires_level"]
    if not ladder_ok and not c["nonwords_after_failed_ladder"]:
        return _done(STAGE_2, False, _accuracy(ladder_words), False, **detail)

    task = c["nonword_task"]
    nonwords = state.results_for(STAGE_2, task)
    if len(nonwords) < c["nonword_items"]:
        return ServeItems(task, c["nonword_items"] - len(nonwords))
    nonword_score = _accuracy(summarize(nonwords))
    passed, in_band = _gate(
        nonword_score, _frac(c["nonword_pass_threshold"]), _frac(c["borderline_margin"])
    )
    return _done(
        STAGE_2,
        ladder_ok and passed,
        _accuracy(ladder_words),
        ladder_ok and in_band,  # with a failed ladder the nonwords cannot change the level
        nonword_score=float(nonword_score),
        **detail,
    )


# ------------------------------------------------------------------ stages 3 and 4


@dataclass(frozen=True)
class _PassageSummary:
    accuracy: Fraction
    wpm: Fraction
    long_pauses: Fraction  # average per passage


def _passage_summary(passages: tuple[PassageMetrics, ...]) -> _PassageSummary:
    """Combine the passages read; longer passages weigh more. A passage with no words to
    measure gives nothing: with no usable passage every value is 0 (nothing read correctly)."""
    scored = [p for p in passages if p.usable]
    if not scored:
        return _PassageSummary(Fraction(0), Fraction(0), Fraction(0))
    total = sum(p.words_total for p in scored)
    return _PassageSummary(
        accuracy=Fraction(sum(p.words_correct for p in scored), total),
        wpm=sum(_frac(p.wpm) * p.words_total for p in scored) / total,
        long_pauses=Fraction(sum(p.long_pauses for p in scored), len(scored)),
    )


def _decoding_level(state: AssessmentState, cfg: Mapping[str, Any]) -> int:
    return _walk_ladder(state, cfg["stage2"]).highest_passed


def _stage3(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage3"]
    if len(state.passages) < c["passages_per_attempt"]:
        level = _decoding_level(state, cfg)  # stage3.passage_level_source
        return ServeItems(c["task_code"], c["passages_per_attempt"] - len(state.passages), level)
    if not any(p.usable for p in state.passages):
        # No words to measure (only rows stored before ASM-2: a silent reading now counts as none
        # of the passage's words read). Nothing was shown to be read correctly, so the stage is
        # not passed; there is no accuracy to report, so the score stays empty (as
        # connected_text's).
        return StageComplete(STAGE_3, StageOutcome.FAIL)
    accuracy = _passage_summary(state.passages).accuracy
    passed, in_band = _gate(
        accuracy, _frac(c["accuracy_pass_threshold"]), _frac(c["borderline_margin"])
    )
    return _done(STAGE_3, passed, accuracy, in_band)


def _benchmark_wpm(grade: int, c: Mapping[str, Any]) -> Fraction:
    table = {int(g): v for g, v in c["wpm_benchmark_by_grade"].items()}
    nearest = min(table, key=lambda g: (abs(g - grade), g))
    return _frac(table[nearest])


def _stage4(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    """Fluency, computed from the Stage 3 passage: nothing new is served."""
    c = cfg["stage4"]
    summary = _passage_summary(state.passages)
    ratio = summary.wpm / _benchmark_wpm(state.grade, c)
    wpm_ok, in_band = _gate(
        ratio, _frac(c["wpm_pass_fraction_of_benchmark"]), _frac(c["borderline_margin"])
    )
    pauses_ok = summary.long_pauses <= c["max_long_pauses"]
    return _done(
        STAGE_4,
        wpm_ok and pauses_ok,
        min(ratio, 1),  # the stage score is capped at 1.0; the raw ratio goes in the detail
        in_band and pauses_ok,  # too many pauses fails the stage whatever the speed
        wpm_ratio=float(ratio),
        wpm=float(summary.wpm),
        long_pauses=float(summary.long_pauses),
    )


# ------------------------------------------------------------------------- stage 5


def _stage5(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    """Comprehension sets the status only: good with at least stage5.good_min_correct right
    answers out of stage5.questions, needs support otherwise. Every answer is scored."""
    c = cfg["stage5"]
    questions = state.results_for(STAGE_5)
    if len(questions) < c["questions"]:
        level = _decoding_level(state, cfg)
        return ServeItems(c["task_code"], c["questions"] - len(questions), level)
    s = summarize(questions)
    return _done(STAGE_5, s.n_correct >= c["good_min_correct"], _accuracy(s), False)


# ------------------------------------------------------------------- decision, driver

_EVALUATORS = {
    STAGE_1: _stage1,
    STAGE_2: _stage2,
    STAGE_3: _stage3,
    STAGE_4: _stage4,
    STAGE_5: _stage5,
}


def _decide(state: AssessmentState, cfg: Mapping[str, Any]) -> Decision:
    gate_stage = next(
        (
            s
            for s in STAGES[:-1]
            if s in state.stage_results and state.stage_results[s].outcome is not StageOutcome.PASS
        ),
        None,
    )
    stage_reached = gate_stage or STAGE_5
    borderline = any(r.borderline for r in state.stage_results.values())
    stop_reason = None

    if gate_stage == STAGE_1:
        decoding_level = cfg["stage1"]["decoding_level_on_fail"]
    else:
        decoding_level = _decoding_level(state, cfg)
    passage_level = max(decoding_level, cfg["stage2"]["levels"][0])

    c5 = cfg["stage5"]
    comprehension = c5["status_not_assessed"]
    failed_stage = None
    profile = None
    if gate_stage is None:
        outcome = AssessmentOutcome.COMPLETED
        profile = cfg["stage4"]["reading_profile_on_pass"]
        passed5 = state.stage_results[STAGE_5].outcome is StageOutcome.PASS
        comprehension = c5["status_good"] if passed5 else c5["status_needs_support"]
    elif state.stage_results[gate_stage].outcome is StageOutcome.FAIL:
        outcome = AssessmentOutcome.STOPPED_AT_GATE
        profile = cfg[f"stage{gate_stage}"]["reading_profile_on_fail"]
        failed_stage = gate_stage
    else:  # a technical stop: no speech heard
        outcome = AssessmentOutcome.INSUFFICIENT_DATA
        stop_reason = state.stage_results[gate_stage].stop_reason

    return Decision(
        reading_profile=profile,
        comprehension_status=comprehension,
        decoding_level=decoding_level,
        passage_level=passage_level,
        stage_reached=stage_reached,
        failed_stage=failed_stage,
        assessment_outcome=outcome,
        borderline_decision=borderline,
        stop_reason=stop_reason,
    )


def next_action(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    """What happens next, given the responses so far."""
    check_config(cfg)
    for stage in STAGES:
        stored = state.stage_results.get(stage)
        if stored is None:
            return _technical_stop(state, stage, _EVALUATORS[stage](state, cfg), cfg)
        if stage != STAGE_5 and stored.outcome is not StageOutcome.PASS:
            return Finish(_decide(state, cfg))  # early exit: later stages are never served
    return Finish(_decide(state, cfg))
