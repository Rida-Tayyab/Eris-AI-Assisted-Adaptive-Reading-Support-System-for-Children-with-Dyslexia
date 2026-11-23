"""Stage state machine for the adaptive reading assessment (D2-2).

Pure decision logic: no database, speech model, network or clock. The service layer loads an
`AssessmentState`, calls `next_action(state, config)`, does what the returned `Action` says
(fetch items, record a stage result, restart the mic check, save the profile) and calls again.
The same state always gives the same action.

Every number (pass marks, margins, counts, benchmarks, limits) is read from the config passed
in (assessment_config.json). The only literals in this file are the stage numbers.

How the caller drives it
------------------------
* `ServeItems` / `ServeExtraItems`: fetch those items from the content bank (excluding items
  already used), present them, and add one `ItemResult` per item (stage 3 and 4 passages add a
  `PassageMetrics` instead). Mark results from `ServeExtraItems` with `pool=ItemPool.EXTRA`, or
  `ItemPool.SPARE` when `reason` is `REPLACEMENT`. Every result counts toward the per-stage limit
  on extra items, whatever its status, so a child never gets more than the configured number.
* `StageComplete`: store the stage outcome in `state.stage_results`, then call again.
* `RepeatMicCheck`: clear the stage 1 results of the current attempt, add one to
  `stage1_repeats`, and run the mic check and stage 1 again.
* `Finish`: store the decision. Nothing more is served.

Results describe reading-support needs only; they are not a clinical assessment.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import Any

from app.assessment.results import ItemPool, ItemResult, summarize
from app.db.enums import ResponseStatus, StageOutcome

STAGE_1, STAGE_2, STAGE_3, STAGE_4, STAGE_5 = 1, 2, 3, 4, 5
STAGES = (STAGE_1, STAGE_2, STAGE_3, STAGE_4, STAGE_5)

LOWER_LEVEL = "lower_level"
THRESHOLD = "threshold"


class AssessmentOutcome(StrEnum):
    COMPLETED = "completed"  # all five stages were run
    STOPPED_AT_GATE = (
        "stopped_at_gate"  # a stage from 1 to 4 was not passed; later stages not served
    )
    INSUFFICIENT_DATA = "insufficient_data"  # not enough usable answers to place the child


class ExtraReason(StrEnum):
    BORDERLINE = "borderline"  # score inside the check-again zone
    REPLACEMENT = "replacement"  # replaces an item that could not be scored


# ---------------------------------------------------------------- state (input)


@dataclass(frozen=True)
class PassageMetrics:
    """What the speech pipeline reports for one read passage (Stages 3 and 4 share it)."""

    words_total: int
    words_correct: int
    wpm: float  # words read correctly per minute
    long_pauses: int
    status: ResponseStatus = ResponseStatus.SCORED
    extra_for_stage: int | None = None  # None = planned passage; 3 or 4 = extra passage

    def __post_init__(self) -> None:
        if self.status is ResponseStatus.SCORED and not 0 <= self.words_correct <= self.words_total:
            raise ValueError("words_correct must be between 0 and words_total")

    @property
    def accuracy(self) -> Fraction:
        return Fraction(self.words_correct, self.words_total)


@dataclass(frozen=True)
class StageResult:
    """A stage outcome the caller stored after a `StageComplete` action."""

    outcome: StageOutcome
    score: float | None = None
    borderline: bool = False  # settled inside the check-again zone after the extra items
    extra_items_used: bool = False  # the check-again zone triggered extra items in this stage


@dataclass(frozen=True)
class AssessmentState:
    grade: int
    results: tuple[ItemResult, ...] = ()
    passages: tuple[PassageMetrics, ...] = ()
    stage_results: Mapping[int, StageResult] = field(default_factory=dict)
    stage1_repeats: int = 0

    @property
    def current_stage(self) -> int | None:
        """First stage without a stored outcome (None once all five are stored)."""
        return next((s for s in STAGES if s not in self.stage_results), None)

    def results_for(
        self, stage: int, task_code: str | None = None, pool: ItemPool | None = None
    ) -> list[ItemResult]:
        return [
            r
            for r in self.results
            if r.stage == stage
            and (task_code is None or r.task_code == task_code)
            and (pool is None or r.pool is pool)
        ]

    def extra_items_used(self, stage: int) -> int:
        """Extra items (borderline or passages) already used in a stage."""
        if stage in (STAGE_3, STAGE_4):
            return sum(1 for p in self.passages if p.extra_for_stage == stage)
        return len(self.results_for(stage, pool=ItemPool.EXTRA))


# --------------------------------------------------------------- actions (output)


@dataclass(frozen=True)
class ServeItems:
    task_code: str
    count: int
    level: int | None = None  # passage / question level, when the task has one


@dataclass(frozen=True)
class ServeExtraItems:
    stage: int
    task_code: str
    count: int
    level: int | None = None
    reason: ExtraReason = ExtraReason.BORDERLINE


@dataclass(frozen=True)
class RepeatMicCheck:
    reason: str = StageOutcome.INSUFFICIENT_DATA.value


@dataclass(frozen=True)
class StageComplete:
    stage: int
    outcome: StageOutcome
    score: float | None = None
    borderline: bool = False
    extra_items_used: bool = False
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
    borderline_decision: bool  # a stage was settled inside the check-again zone after extras


@dataclass(frozen=True)
class Finish:
    decision: Decision


Action = ServeItems | ServeExtraItems | RepeatMicCheck | StageComplete | Finish


# ------------------------------------------------------------------ shared helpers


def _frac(value: float | int | str) -> Fraction:
    """Exact decimal value, so a score exactly on a pass mark is never lost to float error."""
    return Fraction(str(value))


def check_config(cfg: Mapping[str, Any]) -> None:
    """Reject settings this machine does not implement, instead of silently ignoring them."""
    if cfg["borderline"]["resolve_by"] not in (LOWER_LEVEL, THRESHOLD):
        raise ValueError(f"borderline.resolve_by must be {LOWER_LEVEL!r} or {THRESHOLD!r}")
    if not cfg["stage2"]["stop_at_first_failed_level"]:
        raise ValueError("stage2.stop_at_first_failed_level=false is not supported")
    if cfg["stage3"]["passage_level_source"] != "decoding_level":
        raise ValueError("stage3.passage_level_source must be 'decoding_level'")
    if cfg["stage4"]["grade_outside_table"] != "use_nearest":
        raise ValueError("stage4.grade_outside_table must be 'use_nearest'")


def _gate(
    score: Fraction, mark: Fraction, margin: Fraction, extras_left: int, cfg: Mapping[str, Any]
) -> tuple[int, bool, bool]:
    """Decide one pass mark. Returns (extra items to serve, passed, settled_in_zone).

    A score within `margin` of the pass mark (either side, edges included) asks for the
    remaining extra items. Once none are left, a score still in the zone follows
    `borderline.resolve_by`. The first value is non-zero only while extras are still wanted.
    A margin of zero means the stage has no zone: the score is compared with the mark directly.
    """
    in_zone = margin > 0 and abs(score - mark) <= margin
    if not in_zone:
        return 0, score >= mark, False
    if extras_left > 0:
        return extras_left, False, False
    if cfg["borderline"]["resolve_by"] == LOWER_LEVEL:
        return 0, False, True
    return 0, score >= mark, True


def _done(
    state: AssessmentState,
    stage: int,
    passed: bool,
    score: Fraction | None,
    borderline: bool,
    **detail: Any,
) -> StageComplete:
    return StageComplete(
        stage,
        StageOutcome.PASS if passed else StageOutcome.FAIL,
        None if score is None else float(score),
        borderline,
        state.extra_items_used(stage) > 0,
        detail,
    )


def _insufficient(state: AssessmentState, stage: int, **detail: Any) -> StageComplete:
    return StageComplete(
        stage,
        StageOutcome.INSUFFICIENT_DATA,
        None,
        False,
        state.extra_items_used(stage) > 0,
        detail,
    )


# ------------------------------------------------------------------------- stage 1


def _stage1(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage1"]
    results = state.results_for(STAGE_1)
    for task in c["task_order"]:
        missing = c["item_counts"][task] - len(state.results_for(STAGE_1, task, ItemPool.CORE))
        if missing > 0:
            return ServeItems(task, missing)

    summary = summarize(results)
    if summary.scorable < c["min_scorable_items"]:
        if state.stage1_repeats < c["max_stage_repeats_on_insufficient_data"]:
            return RepeatMicCheck()
        return _insufficient(state, STAGE_1)

    extras_left = c["extra_items_on_borderline"] - state.extra_items_used(STAGE_1)
    extras, passed, in_zone = _gate(
        summary.accuracy,
        _frac(c["pass_threshold"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(STAGE_1, c["extra_item_task"], extras)
    return _done(state, STAGE_1, passed, summary.accuracy, in_zone)


# ------------------------------------------------------------------------- stage 2


class _Level(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNDECIDED = "undecided"


@dataclass(frozen=True)
class _Ladder:
    highest_passed: int
    failed_level: int | None
    undecided: bool
    pending: Action | None


def _level_status(results: list[ItemResult], c: Mapping[str, Any]) -> _Level:
    """Unscorable and skipped words are never wrong: a level fails only when too many words
    are wrong for it to be passed, and stays undecided while unscorable words leave it open."""
    s = summarize(results)
    if s.correct >= c["level_pass_min_correct"]:
        return _Level.PASS
    if s.incorrect > c["words_per_level"] - c["level_pass_min_correct"]:
        return _Level.FAIL
    return _Level.UNDECIDED


def _walk_ladder(state: AssessmentState, c: Mapping[str, Any]) -> _Ladder:
    highest = 0
    for level in c["levels"]:
        task = c["level_task"][str(level)]
        core = state.results_for(STAGE_2, task, ItemPool.CORE)
        if len(core) < c["words_per_level"]:
            return _Ladder(
                highest, None, False, ServeItems(task, c["words_per_level"] - len(core), level)
            )
        counted = core + state.results_for(STAGE_2, task, ItemPool.SPARE)
        status = _level_status(counted, c)
        if status is _Level.UNDECIDED:
            spare_left = c["spare_words_per_level"] - len(
                state.results_for(STAGE_2, task, ItemPool.SPARE)
            )
            if spare_left > 0:
                need = min(spare_left, c["words_per_level"] - summarize(counted).scorable)
                pending = ServeExtraItems(STAGE_2, task, need, level, ExtraReason.REPLACEMENT)
                return _Ladder(highest, None, False, pending)
            return _Ladder(highest, None, True, None)
        if status is _Level.FAIL:
            return _Ladder(highest, level, False, None)
        highest = level
    return _Ladder(highest, None, False, None)


def _stage2(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage2"]
    ladder = _walk_ladder(state, c)
    if ladder.pending:
        return ladder.pending
    if ladder.undecided:
        return _insufficient(state, STAGE_2, decoding_level=ladder.highest_passed)
    ladder_words = summarize(
        r
        for r in state.results_for(STAGE_2)
        if r.task_code in c["level_task"].values() and r.pool is not ItemPool.EXTRA
    )
    detail = {"decoding_level": ladder.highest_passed}
    ladder_ok = ladder.highest_passed >= c["pass_requires_level"]
    if not ladder_ok and not c["nonwords_after_failed_ladder"]:
        return _done(state, STAGE_2, False, ladder_words.accuracy, False, **detail)

    task = c["nonword_task"]
    core = state.results_for(STAGE_2, task, ItemPool.CORE)
    if len(core) < c["nonword_items"]:
        return ServeItems(task, c["nonword_items"] - len(core))
    spares = state.results_for(STAGE_2, task, ItemPool.SPARE)
    extras_used = state.extra_items_used(STAGE_2)
    reserve_left = c["spare_nonword_items"] - len(spares) - extras_used
    replace = c["nonword_items"] - summarize(core + spares).scorable
    if replace > 0 and reserve_left > 0:
        return ServeExtraItems(
            STAGE_2, task, min(replace, reserve_left), reason=ExtraReason.REPLACEMENT
        )

    summary = summarize(state.results_for(STAGE_2, task))
    if summary.accuracy is None:
        return _insufficient(state, STAGE_2, **detail)
    extras_left = max(0, min(c["extra_items_on_borderline"] - extras_used, reserve_left))
    extras, passed, in_zone = _gate(
        summary.accuracy,
        _frac(c["nonword_pass_threshold"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(STAGE_2, task, extras)
    return _done(
        state,
        STAGE_2,
        ladder_ok and passed,
        ladder_words.accuracy,
        in_zone,
        nonword_score=float(summary.accuracy),
        **detail,
    )


# ------------------------------------------------------------------ stages 3 and 4


@dataclass(frozen=True)
class _PassageSummary:
    accuracy: Fraction
    wpm: Fraction
    long_pauses: Fraction  # average per passage


def _passage_summary(passages: list[PassageMetrics]) -> _PassageSummary | None:
    """Combine the scorable passages; longer passages weigh more. None if none were scorable."""
    scored = [p for p in passages if p.status is ResponseStatus.SCORED and p.words_total]
    if not scored:
        return None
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
    level = _decoding_level(state, cfg)  # stage3.passage_level_source
    planned = [p for p in state.passages if p.extra_for_stage is None]
    if len(planned) < c["passages_per_attempt"]:
        return ServeItems(c["task_code"], c["passages_per_attempt"] - len(planned), level)

    summary = _passage_summary([p for p in state.passages if p.extra_for_stage in (None, STAGE_3)])
    if summary is None:
        return _insufficient(state, STAGE_3)
    extras_left = c["extra_passages_on_borderline"] - state.extra_items_used(STAGE_3)
    extras, passed, in_zone = _gate(
        summary.accuracy,
        _frac(c["accuracy_pass_threshold"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(STAGE_3, c["task_code"], extras, level)
    return _done(state, STAGE_3, passed, summary.accuracy, in_zone)


def _benchmark_wpm(grade: int, c: Mapping[str, Any]) -> Fraction:
    table = {int(g): v for g, v in c["wpm_benchmark_by_grade"].items()}
    nearest = min(table, key=lambda g: (abs(g - grade), g))
    return _frac(table[nearest])


def _stage4(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage4"]
    summary = _passage_summary(list(state.passages))
    if summary is None:
        return _insufficient(state, STAGE_4)
    ratio = summary.wpm / _benchmark_wpm(state.grade, c)
    extras_left = c["extra_passages_on_borderline"] - state.extra_items_used(STAGE_4)
    extras, wpm_ok, in_zone = _gate(
        ratio,
        _frac(c["wpm_pass_fraction_of_benchmark"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(
            STAGE_4, cfg["stage3"]["task_code"], extras, _decoding_level(state, cfg)
        )
    pauses_ok = summary.long_pauses <= c["max_long_pauses"]
    return _done(
        state,
        STAGE_4,
        wpm_ok and pauses_ok,
        min(ratio, 1),  # the stage score is capped at 1.0; the raw ratio goes in the detail
        in_zone,
        wpm_ratio=float(ratio),
        wpm=float(summary.wpm),
        long_pauses=float(summary.long_pauses),
    )


# ------------------------------------------------------------------------- stage 5


def _stage5(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    """Comprehension sets the status only. A question that could not be scored is replaced from
    the spare questions; if the status is still open after that, `needs_support` is used so that
    an Independent Reader always carries a status."""
    c = cfg["stage5"]
    core = state.results_for(STAGE_5, pool=ItemPool.CORE)
    if len(core) < c["questions"]:
        return ServeItems(c["task_code"], c["questions"] - len(core), _decoding_level(state, cfg))
    spares = state.results_for(STAGE_5, pool=ItemPool.SPARE)
    s = summarize(core + spares)
    good = s.correct >= c["good_min_correct"]
    out_of_reach = s.incorrect > c["questions"] - c["good_min_correct"]
    spare_left = c["spare_questions"] - len(spares)
    if not good and not out_of_reach and spare_left > 0:
        return ServeExtraItems(
            STAGE_5,
            c["task_code"],
            min(spare_left, c["questions"] - s.scorable),
            _decoding_level(state, cfg),
            ExtraReason.REPLACEMENT,
        )
    return _done(state, STAGE_5, good, s.accuracy, False)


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

    if gate_stage == STAGE_1 and state.stage_results[STAGE_1].outcome is StageOutcome.FAIL:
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
        passed = state.stage_results[STAGE_5].outcome is StageOutcome.PASS
        comprehension = c5["status_good"] if passed else c5["status_needs_support"]
    elif state.stage_results[gate_stage].outcome is StageOutcome.FAIL:
        outcome = AssessmentOutcome.STOPPED_AT_GATE
        profile = cfg[f"stage{gate_stage}"]["reading_profile_on_fail"]
        failed_stage = gate_stage
    else:
        outcome = AssessmentOutcome.INSUFFICIENT_DATA

    return Decision(
        reading_profile=profile,
        comprehension_status=comprehension,
        decoding_level=decoding_level,
        passage_level=passage_level,
        stage_reached=stage_reached,
        failed_stage=failed_stage,
        assessment_outcome=outcome,
        borderline_decision=borderline,
    )


def next_action(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    """What happens next, given the responses so far."""
    check_config(cfg)
    for stage in STAGES:
        stored = state.stage_results.get(stage)
        if stored is None:
            return _EVALUATORS[stage](state, cfg)
        if stage != STAGE_5 and stored.outcome is not StageOutcome.PASS:
            return Finish(_decide(state, cfg))  # early exit: later stages are never served
    return Finish(_decide(state, cfg))
