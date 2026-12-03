"""Stage state machine for the adaptive reading assessment (D2-2).

Pure decision logic: no database, speech model, network or clock. The service layer loads an
`AssessmentState`, calls `next_action(state, config)`, does what the returned `Action` says
(fetch items, record a stage result, restart the mic check, save the profile) and calls again.
The same state always gives the same action.

Every number (pass marks, margins, counts, benchmarks, limits) is read from the config passed
in (assessment_config.json). The only literals in this file are the stage numbers.

How the caller drives it
------------------------
* Item results are the D2-1 `ItemResult` (app.assessment.scoring). Every answer is scored
  (correct or wrong; no response is wrong), so an item is never served again. Pass every stored
  result of the session; `counted_results` picks the one that counts for each item.
* `ServeItems` / `ServeExtraItems`: fetch those items from the content bank (excluding items
  already used), present them, and add one `ItemResult` per item (stage 3 and 4 passages add a
  `PassageMetrics` instead). Results from `ServeExtraItems` carry `pool=ItemPool.EXTRA`;
  passages carry `extra_for_stage` and, for a replacement, `is_replacement=True`. Every one
  counts toward its configured limit.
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
THRESHOLD = "threshold"


class AssessmentOutcome(StrEnum):
    COMPLETED = "completed"  # all five stages were run
    STOPPED_AT_GATE = (
        "stopped_at_gate"  # a stage from 1 to 4 was not passed; later stages not served
    )
    INSUFFICIENT_DATA = "insufficient_data"  # no passage with any words to measure


class StopReason(StrEnum):
    """Why a stage ended without a result: the microphone most likely did not work."""

    SILENT_MIC_CHECK = "silent_mic_check"  # no speech at all in the mic check
    NO_SPEECH = "no_speech"  # no speech in any spoken answer of the stage


class ExtraReason(StrEnum):
    BORDERLINE = "borderline"  # score inside the check-again zone
    REPLACEMENT = "replacement"  # replaces a passage with no words to measure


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
    is_replacement: bool = False  # served because a passage could not be scored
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
    borderline: bool = False  # settled inside the check-again zone after the extra items
    extra_items_used: bool = False  # the check-again zone triggered extra items in this stage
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

    def results_for(
        self, stage: int, task_code: str | None = None, pool: ItemPool | None = None
    ) -> list[ItemResult]:
        """The counted result of each item (retries and repeated runs never count twice)."""
        return [
            r
            for r in counted_results(self.results)
            if r.stage_no == stage
            and (task_code is None or r.task_code == task_code)
            and (pool is None or r.pool is pool)
        ]

    def extra_items_used(self, stage: int) -> int:
        """Check-again extras (items or passages) used in a stage; replacements not included."""
        if stage in (STAGE_3, STAGE_4):
            return sum(
                1 for p in self.passages if p.extra_for_stage == stage and not p.is_replacement
            )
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
    # Why the session placed nobody when no speech was heard (insufficient_data only).
    stop_reason: StopReason | None = None


@dataclass(frozen=True)
class Finish:
    decision: Decision


Action = ServeItems | ServeExtraItems | StageComplete | Finish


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


def _accuracy(summary: Summary) -> Fraction | None:
    """Exact correct / scorable (`Summary.score` is a float, too coarse for the zone edges)."""
    return Fraction(summary.n_correct, summary.n_scorable) if summary.n_scorable else None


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


# ------------------------------------------------------------------ technical stop


def spoken_tasks(cfg: Mapping[str, Any]) -> set[str]:
    """Item tasks answered by speech: Stage 1 per stage1.task_response_type, all of Stage 2."""
    stage1 = {t for t, kind in cfg["stage1"]["task_response_type"].items() if kind == "speech"}
    c2 = cfg["stage2"]
    return stage1 | set(c2["level_task"].values()) | {c2["nonword_task"]}


def _no_speech_in_stage(state: AssessmentState, stage: int, cfg: Mapping[str, Any]) -> bool:
    """True when the stage had spoken answers and not one of them had any speech."""
    if stage == STAGE_3:
        own = [p for p in state.passages if p.extra_for_stage in (None, STAGE_3)]
        return bool(own) and all(p.no_speech for p in own)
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
    return _insufficient(state, stage, reason=StopReason.NO_SPEECH.value)


# ------------------------------------------------------------------------- stage 1


def _stage1(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage1"]
    if state.mic_check_heard is False and cfg["technical_stop"]["stop_on_silent_mic_check"]:
        return _insufficient(state, STAGE_1, reason=StopReason.SILENT_MIC_CHECK.value)
    for task in c["task_order"]:
        missing = c["item_counts"][task] - len(state.results_for(STAGE_1, task, ItemPool.CORE))
        if missing > 0:
            return ServeItems(task, missing)

    summary = summarize(state.results_for(STAGE_1))
    if not summary.n_scorable:  # only possible with rows stored before every answer was scored
        return _insufficient(state, STAGE_1)
    extras_left = c["extra_items_on_borderline"] - state.extra_items_used(STAGE_1)
    extras, passed, in_zone = _gate(
        _accuracy(summary),
        _frac(c["pass_threshold"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(STAGE_1, c["extra_item_task"], extras)
    return _done(state, STAGE_1, passed, _accuracy(summary), in_zone)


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
        core = state.results_for(STAGE_2, task, ItemPool.CORE)
        if len(core) < c["words_per_level"]:
            return _Ladder(highest, None, ServeItems(task, c["words_per_level"] - len(core), level))
        counted = core + state.results_for(STAGE_2, task, ItemPool.SPARE)
        if summarize(counted).n_correct < c["level_pass_min_correct"]:
            return _Ladder(highest, level, None)
        highest = level
    return _Ladder(highest, None, None)


def _stage2(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage2"]
    ladder = _walk_ladder(state, c)
    if ladder.pending:
        return ladder.pending
    ladder_words = summarize(
        r
        for r in state.results_for(STAGE_2)
        if r.task_code in c["level_task"].values() and r.pool is not ItemPool.EXTRA
    )
    detail = {"decoding_level": ladder.highest_passed}
    ladder_ok = ladder.highest_passed >= c["pass_requires_level"]
    if not ladder_ok and not c["nonwords_after_failed_ladder"]:
        return _done(state, STAGE_2, False, _accuracy(ladder_words), False, **detail)

    task = c["nonword_task"]
    core = state.results_for(STAGE_2, task, ItemPool.CORE)
    if len(core) < c["nonword_items"]:
        return ServeItems(task, c["nonword_items"] - len(core))
    spares = state.results_for(STAGE_2, task, ItemPool.SPARE)
    extras_used = state.extra_items_used(STAGE_2)
    # Borderline extras come from the spare nonwords (stage2.spare_nonword_items).
    reserve_left = c["spare_nonword_items"] - len(spares) - extras_used

    summary = summarize(state.results_for(STAGE_2, task))
    if not summary.n_scorable:  # only possible with rows stored before every answer was scored
        if not ladder_ok:  # the ladder has already decided the stage
            return _done(state, STAGE_2, False, _accuracy(ladder_words), False, **detail)
        return _insufficient(state, STAGE_2, **detail)
    extras_left = max(0, min(c["extra_items_on_borderline"] - extras_used, reserve_left))
    extras, passed, in_zone = _gate(
        _accuracy(summary),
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
        _accuracy(ladder_words),
        in_zone,
        nonword_score=float(_accuracy(summary)),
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
    scored = [p for p in passages if p.usable]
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


def _passage_room(state: AssessmentState, cfg: Mapping[str, Any]) -> int:
    """Passages still available to this session (the content bank holds a few per level)."""
    return max(0, cfg["stage3"]["max_passages_per_session"] - len(state.passages))


def _passage_replacements(
    state: AssessmentState, stage: int, planned: int, cfg: Mapping[str, Any]
) -> int:
    """Passages to serve in place of unusable ones. Stage 3 owns the planned passage and its
    own extras; stage 4 owns only its extras."""
    own = [
        p
        for p in state.passages
        if p.extra_for_stage == stage or (stage == STAGE_3 and p.extra_for_stage is None)
    ]
    needed = planned + state.extra_items_used(stage) - sum(1 for p in own if p.usable)
    spare_left = cfg[f"stage{stage}"]["spare_passages"] - sum(1 for p in own if p.is_replacement)
    return max(0, min(needed, spare_left, _passage_room(state, cfg)))


def _stage3(state: AssessmentState, cfg: Mapping[str, Any]) -> Action:
    c = cfg["stage3"]
    level = _decoding_level(state, cfg)  # stage3.passage_level_source
    planned = [p for p in state.passages if p.extra_for_stage is None]
    if len(planned) < c["passages_per_attempt"]:
        return ServeItems(c["task_code"], c["passages_per_attempt"] - len(planned), level)
    replace = _passage_replacements(state, STAGE_3, c["passages_per_attempt"], cfg)
    if replace:
        return ServeExtraItems(STAGE_3, c["task_code"], replace, level, ExtraReason.REPLACEMENT)

    summary = _passage_summary([p for p in state.passages if p.extra_for_stage in (None, STAGE_3)])
    if summary is None:
        return _insufficient(state, STAGE_3)
    extras_left = min(
        c["extra_passages_on_borderline"] - state.extra_items_used(STAGE_3),
        _passage_room(state, cfg),
    )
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
    task, level = cfg["stage3"]["task_code"], _decoding_level(state, cfg)
    replace = _passage_replacements(state, STAGE_4, 0, cfg)
    if replace:
        return ServeExtraItems(STAGE_4, task, replace, level, ExtraReason.REPLACEMENT)
    summary = _passage_summary(list(state.passages))
    if summary is None:
        return _insufficient(state, STAGE_4)
    ratio = summary.wpm / _benchmark_wpm(state.grade, c)
    extras_left = min(
        c["extra_passages_on_borderline"] - state.extra_items_used(STAGE_4),
        _passage_room(state, cfg),
    )
    extras, wpm_ok, in_zone = _gate(
        ratio,
        _frac(c["wpm_pass_fraction_of_benchmark"]),
        _frac(c["borderline_margin"]),
        extras_left,
        cfg,
    )
    if extras:
        return ServeExtraItems(STAGE_4, task, extras, level)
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
    """Comprehension sets the status only: good with at least stage5.good_min_correct right
    answers out of stage5.questions, needs support otherwise. Every answer is scored."""
    c = cfg["stage5"]
    core = state.results_for(STAGE_5, pool=ItemPool.CORE)
    if len(core) < c["questions"]:
        return ServeItems(c["task_code"], c["questions"] - len(core), _decoding_level(state, cfg))
    s = summarize(core)
    if not s.n_scorable:  # only possible with rows stored before every answer was scored
        return _insufficient(state, STAGE_5)
    return _done(state, STAGE_5, s.n_correct >= c["good_min_correct"], _accuracy(s), False)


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
        comprehension = {
            StageOutcome.PASS: c5["status_good"],
            StageOutcome.FAIL: c5["status_needs_support"],
        }.get(state.stage_results[STAGE_5].outcome, c5["status_not_assessed"])
    elif state.stage_results[gate_stage].outcome is StageOutcome.FAIL:
        outcome = AssessmentOutcome.STOPPED_AT_GATE
        profile = cfg[f"stage{gate_stage}"]["reading_profile_on_fail"]
        failed_stage = gate_stage
    else:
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
