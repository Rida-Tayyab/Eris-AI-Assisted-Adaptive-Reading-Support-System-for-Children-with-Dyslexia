"""Table-driven tests for the stage state machine (D2-2, ASM-2, ASM-3).

A scripted child answers whatever the machine serves: `script` maps a task code to the answers
the child gives to that task's items, in the order they are served. `c` correct, `w` wrong,
`n` no response (scored wrong, reason no_response). Passage tasks (S3) take `PassageMetrics`.
If the machine serves something the script does not hold, the test fails, which is how the
early-exit rule is checked; a script answer left over means fewer items were served.

Each stage serves exactly its configured items. A score inside the band (borderline_margin
either side of the pass mark, edges included) takes the lower level with borderline_decision.
"""

import ast
import copy
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from app.assessment import state_machine as sm
from app.assessment.scoring import ItemPool, ItemResult, ScoreReason
from app.assessment.state_machine import (
    AssessmentOutcome,
    AssessmentState,
    Finish,
    PassageMetrics,
    ServeItems,
    StageComplete,
    StageResult,
    StopReason,
    next_action,
)
from app.config import load_config
from app.db.enums import ResponseStatus, StageOutcome

BASE = load_config()
# These tests check the gate and borderline rules at the reference pass marks. Config 1.14.0 lowers
# them (see each stage's pass_mark_note); the rules themselves are the same.
BASE["stage1"]["pass_threshold"] = 0.70
BASE["stage2"]["nonword_pass_threshold"] = 0.50
BASE["stage3"]["accuracy_pass_threshold"] = 0.90
# Likewise the reference Stage 2 counts: 3 words per level (2 correct to pass) and 4 nonwords.
# Config 1.15.0 shortens Stage 2 (see stage2.counts_note); per-level counts have
# their own tests below.
BASE["stage2"]["words_per_level"] = 3
BASE["stage2"]["level_pass_min_correct"] = 2
BASE["stage2"]["nonword_items"] = 4
ANSWERS = {
    "c": (ResponseStatus.SCORED, True, None),
    "w": (ResponseStatus.SCORED, False, None),
    "n": (ResponseStatus.SCORED, False, ScoreReason.NO_RESPONSE),
}
LEGACY_UNSCORABLE = ResponseStatus("unscorable")  # only in rows stored before ASM-2
BENCH_3 = 97  # grade 3 benchmark in the config


def make_cfg(overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(BASE)
    for path, value in (overrides or {}).items():
        *parents, last = path.split(".")
        node = cfg
        for key in parents:
            node = node[key]
        node[last] = value
    return cfg


def passage(correct: int, total: int = 100, wpm: float = 100, pauses: int = 0) -> PassageMetrics:
    return PassageMetrics(words_total=total, words_correct=correct, wpm=wpm, long_pauses=pauses)


def ranked(n_correct: int, counts: dict, wrong: str = "w") -> dict:
    """Stage 1 script: the first `n_correct` items right, the rest `wrong`."""
    script, left = {}, n_correct
    for task, n in counts.items():
        k = min(left, n)
        script[task] = "c" * k + wrong * (n - k)
        left -= k
    return script


def s1(n_correct: int) -> dict:
    return ranked(n_correct, BASE["stage1"]["item_counts"])


S1_PASS = s1(10)
L_PASS = {"2A": "ccc", "2B": "ccc", "2C": "ccc", "2D": "ccc"}
S2_PASS = {**L_PASS, "2E": "cccc"}
GOOD_PASSAGE = [passage(98, wpm=100)]  # 98%; 103% of the grade 3 benchmark (97)
S5_GOOD = "cccc"
FULL = {**S1_PASS, **S2_PASS, "S3": GOOD_PASSAGE}


def item(
    stage: int,
    task: str,
    status: ResponseStatus,
    correct: bool | None = None,
    *,
    item_id: int,
    level: int | None = None,
    attempt: int = 1,
    reason: ScoreReason | None = None,
    pool: ItemPool = ItemPool.CORE,
) -> ItemResult:
    return ItemResult(
        item_id=item_id,
        stage_run_id=stage * 10,
        task_code=task,
        stage_no=stage,
        level=level,
        status=status,
        correct=correct,
        response_time_ms=None,
        attempt_no=attempt,
        reason=reason,
        pool=pool,
    )


def stage_of(task: str) -> int:
    return {"S3": 3, "S5": 5}.get(task) or int(task[0])


@dataclass
class Run:
    actions: list
    state: AssessmentState
    leftover: dict

    @property
    def last(self):
        return self.actions[-1]

    @property
    def decision(self) -> sm.Decision:
        assert isinstance(self.last, Finish), self.last
        return self.last.decision

    @property
    def stage_completes(self) -> list[StageComplete]:
        return [a for a in self.actions if isinstance(a, StageComplete)]

    def completed(self, stage: int) -> StageComplete:
        return next(a for a in self.stage_completes if a.stage == stage)

    @property
    def served(self) -> list[ServeItems]:
        return [a for a in self.actions if isinstance(a, ServeItems)]

    @property
    def served_tasks(self) -> set[str]:
        return {a.task_code for a in self.served}


def run(
    script: dict,
    cfg: dict | None = None,
    grade: int = 3,
    until_stage: int | None = None,
    mic_check_heard: bool | None = True,
):
    cfg = cfg or BASE
    queues = {task: list(answers) for task, answers in script.items()}
    results: list[ItemResult] = []
    passages: list[PassageMetrics] = []
    stage_results: dict[int, StageResult] = {}
    actions: list = []

    def leftover() -> dict:
        return {t: q for t, q in queues.items() if q}

    for _ in range(300):
        state = AssessmentState(
            grade=grade,
            results=tuple(results),
            passages=tuple(passages),
            stage_results=dict(stage_results),
            mic_check_heard=mic_check_heard,
        )
        action = next_action(state, cfg)
        actions.append(action)
        match action:
            case ServeItems():
                for _ in range(action.count):
                    assert queues.get(action.task_code), f"no more answers for {action.task_code}"
                    answer = queues[action.task_code].pop(0)
                    if isinstance(answer, PassageMetrics):
                        passages.append(answer)
                        continue
                    status, correct, reason = ANSWERS[answer]
                    results.append(
                        item(
                            stage_of(action.task_code), action.task_code, status, correct,
                            item_id=len(results) + 1, level=action.level, reason=reason,
                        )
                    )
            case StageComplete():
                reason = action.detail.get("reason")
                stage_results[action.stage] = StageResult(
                    action.outcome,
                    action.score,
                    action.borderline,
                    StopReason(reason) if reason else None,
                )
                if until_stage == action.stage:
                    return Run(actions, state, leftover())
            case Finish():
                return Run(actions, state, leftover())
            case _:
                raise AssertionError(f"unexpected action {action!r}")
    raise AssertionError("machine did not finish")


# ------------------------------------------------------- decision table (acceptance criteria)


def case(id_, script, profile, *, comp="not_assessed", dec, failed, borderline=False, cfg=None):
    expected = dict(profile=profile, comp=comp, dec=dec, failed=failed, borderline=borderline)
    return pytest.param(script, cfg, expected, id=id_)


TWENTY_FIVE = make_cfg({"stage1.item_counts": {"1A": 7, "1B": 6, "1C": 6, "1D": 6}})

PATHS = [
    # S1 under 70% -> emerging_decoder, failed_stage=1, decoding_level=0
    case("s1_50pct", s1(5), "emerging_decoder", dec=0, failed=1),
    # S1 inside the band -> emerging_decoder with borderline_decision
    case("s1_68pct_in_band", ranked(17, TWENTY_FIVE["stage1"]["item_counts"]),
         "emerging_decoder", dec=0, failed=1, borderline=True, cfg=TWENTY_FIVE),
    case("s1_70pct_in_band", s1(7), "emerging_decoder", dec=0, failed=1, borderline=True),
    # S2 ladder stops at the first failed level; decoding_level = highest level passed
    case("s2_fails_level_1", {**S1_PASS, "2A": "cww"}, "developing_decoder", dec=0, failed=2),
    case("s2_fails_level_2", {**S1_PASS, "2A": "ccc", "2B": "wcw"}, "developing_decoder",
         dec=1, failed=2),
    # S2 level 3 not passed, or nonwords under 50% -> developing_decoder
    case("s2_level_3_not_passed", {**S1_PASS, "2A": "ccc", "2B": "cwc", "2C": "wwc"},
         "developing_decoder", dec=2, failed=2),
    case("s2_nonwords_25pct", {**S1_PASS, **L_PASS, "2E": "cwww"}, "developing_decoder",
         dec=4, failed=2),
    case("s2_nonwords_50pct_in_band", {**S1_PASS, **L_PASS, "2E": "ccww"}, "developing_decoder",
         dec=4, failed=2, borderline=True),
    # S3 accuracy under 90% -> developing_reader
    case("s3_80pct", {**S1_PASS, **S2_PASS, "S3": [passage(80)]}, "developing_reader",
         dec=4, failed=3),
    case("s3_94pct_in_band", {**S1_PASS, **S2_PASS, "S3": [passage(94)]}, "developing_reader",
         dec=4, failed=3, borderline=True),
    case("s3_nothing_measurable", {**S1_PASS, **S2_PASS, "S3": [passage(0, 0, 0)]},
         "developing_reader", dec=4, failed=3),
    # S4 below 80% of the benchmark, or too many long pauses -> growing_fluency
    case("s4_70pct_of_benchmark", {**FULL, "S3": [passage(98, wpm=0.7 * BENCH_3)]},
         "growing_fluency", dec=4, failed=4),
    case("s4_80pct_of_benchmark_in_band", {**FULL, "S3": [passage(98, wpm=0.8 * BENCH_3)]},
         "growing_fluency", dec=4, failed=4, borderline=True),
    case("s4_too_many_long_pauses",
         {**FULL, "S3": [passage(98, wpm=100, pauses=BASE["stage4"]["max_long_pauses"] + 1)]},
         "growing_fluency", dec=4, failed=4),
    # S5 3 of 4 -> independent_reader + good; 2 of 4 -> independent_reader + needs_support
    case("s5_3_of_4", {**FULL, "S5": "cccw"}, "independent_reader", comp="good", dec=4,
         failed=None),
    case("s5_4_of_4", {**FULL, "S5": S5_GOOD}, "independent_reader", comp="good", dec=4,
         failed=None),
    case("s5_2_of_4", {**FULL, "S5": "ccww"}, "independent_reader", comp="needs_support", dec=4,
         failed=None),
    case("s5_no_response", {**FULL, "S5": "nnnn"}, "independent_reader", comp="needs_support",
         dec=4, failed=None),
    # level 4 failed after level 3 passed: decoding level 3, passage and questions at level 3
    case("s2_level_4_failed_still_passes", {**S1_PASS, **L_PASS, "2D": "wwc", "2E": "cccc",
                                            "S3": GOOD_PASSAGE, "S5": S5_GOOD},
         "independent_reader", comp="good", dec=3, failed=None),
]


@pytest.mark.parametrize(("script", "cfg", "expected"), PATHS)
def test_decision_table(script, cfg, expected):
    d = run(script, cfg).decision
    assert d.reading_profile == expected["profile"]
    assert d.comprehension_status == expected["comp"]
    assert d.decoding_level == expected["dec"]
    assert d.failed_stage == expected["failed"]
    assert d.borderline_decision is expected["borderline"]
    assert d.passage_level == max(expected["dec"], 1)
    assert d.stage_reached == (expected["failed"] or 5)
    want = AssessmentOutcome.COMPLETED if expected["failed"] is None else (
        AssessmentOutcome.STOPPED_AT_GATE
    )
    assert d.assessment_outcome is want  # insufficient_data only from a technical stop


@pytest.mark.parametrize(("script", "cfg", "expected"), PATHS)
def test_every_stage_serves_exactly_the_configured_item_count(script, cfg, expected):
    cfg = cfg or BASE
    r = run(script, cfg)
    assert r.leftover == {}  # every scripted answer was asked for: nothing more, nothing less
    served: dict[str, int] = {}
    for a in r.served:
        served[a.task_code] = served.get(a.task_code, 0) + a.count
    c1, c2 = cfg["stage1"], cfg["stage2"]
    for task, n in served.items():
        if task in c1["item_counts"]:
            assert n == c1["item_counts"][task]
        elif task in c2["level_task"].values():
            assert n == c2["words_per_level"]
        elif task == c2["nonword_task"]:
            assert n == c2["nonword_items"]
        elif task == cfg["stage3"]["task_code"]:
            assert n == cfg["stage3"]["passages_per_attempt"]
        else:
            assert (task, n) == (cfg["stage5"]["task_code"], cfg["stage5"]["questions"])
    # Stage 1 always serves all of its tasks.
    assert set(c1["item_counts"]) <= set(served)


@pytest.mark.parametrize(("script", "cfg", "expected"), PATHS)
def test_next_action_only_serves_completes_or_finishes(script, cfg, expected):
    r = run(script, cfg)
    assert all(isinstance(a, ServeItems | StageComplete | Finish) for a in r.actions)
    assert all(a.outcome in (StageOutcome.PASS, StageOutcome.FAIL) for a in r.stage_completes)
    # Early exit: nothing from a later stage was ever served.
    assert all(stage_of(t) <= r.decision.stage_reached for t in r.served_tasks)
    # The same state always gives the same action.
    assert next_action(r.state, cfg or BASE) == next_action(r.state, cfg or BASE)


def test_the_module_has_no_extra_item_or_repeat_actions():
    for name in ("ServeExtraItems", "ExtraReason", "RepeatMicCheck", "THRESHOLD"):
        assert not hasattr(sm, name), name
    assert sm.Action.__args__ == (ServeItems, StageComplete, Finish)


# ------------------------------------------------------------------------------ the band


@pytest.mark.parametrize(
    ("n_correct", "outcome", "in_band"),
    [
        (12, StageOutcome.FAIL, False),  # 60%: below the band
        (13, StageOutcome.FAIL, True),  # 65%: lower edge
        (14, StageOutcome.FAIL, True),  # 70%: on the pass mark
        (15, StageOutcome.FAIL, True),  # 75%: upper edge
        (16, StageOutcome.PASS, False),  # 80%: above the band
    ],
)
def test_stage1_band_edges_take_the_lower_level(n_correct, outcome, in_band):
    cfg = make_cfg({"stage1.item_counts": {t: 5 for t in BASE["stage1"]["task_order"]}})
    r = run(ranked(n_correct, cfg["stage1"]["item_counts"]), cfg, until_stage=1)
    assert r.stage_completes[0] == StageComplete(1, outcome, n_correct / 20, in_band, {})


@pytest.mark.parametrize(
    ("n_correct", "expected"), [(6, StageOutcome.FAIL), (7, StageOutcome.PASS)]
)
def test_a_margin_of_zero_compares_with_the_pass_mark(n_correct, expected):
    counts = {"1A": 3, "1B": 3, "1C": 2, "1D": 2}
    cfg = make_cfg({"stage1.item_counts": counts, "stage1.borderline_margin": 0.0})
    first = run(ranked(n_correct, counts), cfg, until_stage=1).stage_completes[0]
    assert (first.outcome, first.borderline) == (expected, False)


def test_only_lower_level_is_accepted():
    with pytest.raises(ValueError, match="resolve_by"):
        next_action(AssessmentState(grade=3), make_cfg({"borderline.resolve_by": "threshold"}))


def test_nonwords_in_band_after_a_failed_ladder_are_not_a_borderline_decision():
    cfg = make_cfg({"stage2.nonwords_after_failed_ladder": True})
    r = run({**S1_PASS, "2A": "www", "2E": "ccww"}, cfg)
    assert (r.decision.failed_stage, r.decision.decoding_level) == (2, 0)
    assert r.decision.borderline_decision is False  # the ladder decided the stage


def test_too_many_pauses_with_a_speed_in_band_is_not_a_borderline_decision():
    pauses = BASE["stage4"]["max_long_pauses"] + 1
    r = run({**FULL, "S3": [passage(98, wpm=0.8 * BENCH_3, pauses=pauses)]})
    assert r.decision.failed_stage == 4 and r.decision.borderline_decision is False


# ------------------------------------------------------------------------------ stage scores


def test_stage1_no_response_counts_as_wrong():
    # 8 right, 2 with no response: 8/10 = 80%. Leaving the 2 out (8/8) would be 100%.
    script = {"1A": "nn", "1B": "cc", "1C": "ccc", "1D": "ccc"}
    first = run(script, until_stage=1).stage_completes[0]
    assert (first.outcome, first.score) == (StageOutcome.PASS, pytest.approx(8 / 10))


# ------------------------------------------- no speech at all: a technical stop, not a result


def _stopped(r: Run, stage: int, reason: StopReason) -> None:
    d = r.decision
    assert d.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA
    assert (d.reading_profile, d.failed_stage, d.stop_reason) == (None, None, reason)
    assert r.stage_completes[-1] == StageComplete(
        stage, StageOutcome.INSUFFICIENT_DATA, None, False, {"reason": reason.value}
    )


def test_a_silent_mic_check_stops_before_any_item_is_served():
    r = run({}, mic_check_heard=False)
    assert not r.served_tasks
    _stopped(r, 1, StopReason.SILENT_MIC_CHECK)


def test_a_mic_check_that_heard_anything_lets_stage1_run():
    for heard in (True, None):
        r = run(S1_PASS, mic_check_heard=heard, until_stage=1)
        assert r.completed(1).outcome is StageOutcome.PASS


def test_the_silent_mic_check_rule_can_be_switched_off():
    cfg = make_cfg({"technical_stop.stop_on_silent_mic_check": False})
    r = run(S1_PASS, cfg, mic_check_heard=False, until_stage=1)
    assert r.completed(1).outcome is StageOutcome.PASS


def test_stage1_with_no_response_at_all_is_a_technical_stop_not_a_placement():
    _stopped(run(ranked(0, BASE["stage1"]["item_counts"], "n")), 1, StopReason.NO_SPEECH)


def test_one_spoken_answer_with_speech_is_enough_to_place_the_child():
    # Wrong, but heard: the microphone works, so silence elsewhere is the child's answer.
    script = {"1A": "wn", "1B": "nn", "1C": "nnn", "1D": "nnn"}
    r = run(script)
    assert r.decision.assessment_outcome is AssessmentOutcome.STOPPED_AT_GATE
    assert (r.decision.reading_profile, r.decision.stop_reason) == ("emerging_decoder", None)


def test_stage2_with_no_speech_is_a_technical_stop():
    r = run({**S1_PASS, "2A": "nnn"})
    _stopped(r, 2, StopReason.NO_SPEECH)
    assert r.completed(1).outcome is StageOutcome.PASS


def test_stage3_with_a_silent_passage_is_a_technical_stop():
    silent = replace(passage(0), no_speech=True)
    _stopped(run({**S1_PASS, **S2_PASS, "S3": [silent]}), 3, StopReason.NO_SPEECH)


@pytest.mark.parametrize("answers", ["nnnn", "wwww", "nwnw"])
def test_stage5_is_always_decided_never_insufficient_data(answers):
    # Stage 5 is taps only: it is not a spoken task, so the no-speech stop never applies, and
    # it serves exactly its planned questions (no spares), so it always ends pass or fail. The
    # profile builder relies on this: it rejects insufficient_data at Stage 5 (ASM-4).
    assert BASE["technical_stop"]["stop_on_stage_without_speech"] is True
    assert BASE["stage5"]["task_code"] not in sm.spoken_tasks(BASE)
    r = run({**FULL, "S5": answers})
    assert r.completed(5).outcome is StageOutcome.FAIL
    assert r.decision.assessment_outcome is AssessmentOutcome.COMPLETED
    assert (r.decision.reading_profile, r.decision.comprehension_status) == (
        "independent_reader",
        "needs_support",
    )
    assert not r.leftover


def test_the_no_speech_rule_can_be_switched_off():
    cfg = make_cfg({"technical_stop.stop_on_stage_without_speech": False})
    r = run(ranked(0, BASE["stage1"]["item_counts"], "n"), cfg)
    assert r.decision.assessment_outcome is AssessmentOutcome.STOPPED_AT_GATE
    assert (r.decision.reading_profile, r.decision.decoding_level) == ("emerging_decoder", 0)
    assert r.completed(1).score == 0.0


def test_stage1_serves_core_items_task_by_task_in_config_order():
    r = run(S1_PASS, until_stage=1)
    counts = BASE["stage1"]["item_counts"]
    assert [(a.task_code, a.count) for a in r.served] == [
        (t, counts[t]) for t in BASE["stage1"]["task_order"]
    ]


def test_stage2_score_is_the_share_of_ladder_words_correct_not_the_nonword_score():
    stage2 = run({**S1_PASS, **L_PASS, "2D": "ccw", "2E": "cccw"}, until_stage=2).completed(2)
    assert stage2.score == pytest.approx(11 / 12)
    assert stage2.detail == {"decoding_level": 4, "nonword_score": 0.75}


@pytest.mark.parametrize(
    ("correct", "expected"), [(44, StageOutcome.FAIL), (56, StageOutcome.PASS)]
)
def test_stage2_nonword_pass_mark_outside_the_band(correct, expected):
    cfg = make_cfg({"stage2.nonword_items": 100})
    script = {**S1_PASS, **L_PASS, "2E": "c" * correct + "w" * (100 - correct)}
    assert run(script, cfg, until_stage=2).completed(2).outcome is expected


def test_stage3_passage_level_follows_decoding_level():
    r = run({**S1_PASS, **L_PASS, "2D": "www", "2E": "cccc", "S3": [passage(80)]})
    s3 = next(a for a in r.served if a.task_code == "S3")
    assert (s3.count, s3.level) == (1, 3)
    assert r.decision.passage_level == 3


def test_stage3_with_nothing_measurable_fails_without_a_score_or_a_replacement():
    r = run({**S1_PASS, **S2_PASS, "S3": [passage(0, 0, 0)]})
    assert r.completed(3) == StageComplete(3, StageOutcome.FAIL, None, False, {})
    assert [a.task_code for a in r.served].count("S3") == 1


def test_stage4_score_is_capped_at_one_and_the_raw_ratio_is_kept():
    stage4 = run({**FULL, "S3": [passage(98, wpm=200)]}, until_stage=4).completed(4)
    assert stage4.score == 1.0
    assert stage4.detail["wpm_ratio"] == pytest.approx(200 / BENCH_3)


@pytest.mark.parametrize(("grade", "benchmark"), [(0, 29), (1, 29), (3, 97), (6, 145), (9, 145)])
def test_stage4_benchmark_uses_the_nearest_grade_in_the_table(grade, benchmark):
    assert sm._benchmark_wpm(grade, BASE["stage4"]) == benchmark


def test_stage4_uses_the_childs_grade():
    script = {**FULL, "S5": S5_GOOD}
    assert run(script, grade=3).decision.reading_profile == "independent_reader"
    assert run(script, grade=6).decision.reading_profile == "growing_fluency"  # 100 < 75% of 145


def test_stage5_serves_the_configured_questions_at_the_passage_level():
    r = run({**FULL, "S5": S5_GOOD})
    assert [a for a in r.served if a.task_code == "S5"] == [
        ServeItems("S5", BASE["stage5"]["questions"], 4)
    ]


# --------------------------------------------------------------------------- config rules


def test_changing_a_config_number_changes_the_behaviour():
    cfg = make_cfg({"stage1.pass_threshold": 0.95, "stage1.borderline_margin": 0.0})
    assert run(s1(9), cfg).decision.failed_stage == 1  # 9/10 = 90% < 95%
    assert run(s1(9), until_stage=1).completed(1).outcome is StageOutcome.PASS


def test_no_threshold_is_hard_coded_in_the_state_machine():
    tree = ast.parse(Path(sm.__file__).read_text(encoding="utf-8"))
    numbers = [
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, int | float)
        and not isinstance(n.value, bool)
    ]
    assert not [n for n in numbers if isinstance(n, float)]
    assert set(numbers) <= {0, 1, 2, 3, 4, 5}  # stage numbers and zero only


# ------------------------------------------------------- rows stored before ASM-2 / ASM-3


def test_an_old_unscored_row_and_its_retry_count_once():
    task = BASE["stage1"]["task_order"][0]  # the first Stage 1 task (1C since config 1.14.0)
    first = item(1, task, LEGACY_UNSCORABLE, item_id=1)
    second = item(1, task, ResponseStatus.SCORED, True, item_id=1, attempt=2)
    state = AssessmentState(grade=3, results=(first, second))
    assert state.results_for(1) == [second]
    assert next_action(state, BASE) == ServeItems(task, BASE["stage1"]["item_counts"][task] - 1)


def test_a_stage1_of_only_old_unscored_rows_is_a_fail_not_insufficient_data():
    rows = [
        item(1, t, LEGACY_UNSCORABLE, item_id=10 * i + k)
        for i, (t, n) in enumerate(BASE["stage1"]["item_counts"].items())
        for k in range(n)
    ]
    action = next_action(AssessmentState(grade=3, results=tuple(rows)), BASE)
    assert action == StageComplete(1, StageOutcome.FAIL, 0.0, False, {})


def test_old_extra_items_do_not_count():
    rows = [
        item(1, t, ResponseStatus.SCORED, True, item_id=10 * i + k)
        for i, (t, n) in enumerate(BASE["stage1"]["item_counts"].items())
        for k in range(n)
    ]
    extras = [item(1, "1D", ResponseStatus.SCORED, False, item_id=900 + k, pool=ItemPool.EXTRA)
              for k in range(2)]
    action = next_action(AssessmentState(grade=3, results=tuple(rows + extras)), BASE)
    assert action == StageComplete(1, StageOutcome.PASS, 1.0, False, {})


# ----------------------------------------------- Stage 2 counts per level (config 1.15.0)

# The short Stage 2, from the real config: 1 word at levels 1-3, 2 at level 4 (1 correct passes
# it), 3 nonwords, and 1 nonword right passes.
SHORT_S2 = {
    f"stage2.{key}": load_config()["stage2"][key]
    for key in ("words_per_level", "level_pass_min_correct", "nonword_items",
                "nonword_pass_threshold")
}


def test_the_config_counts_stage2_level_by_level():
    assert SHORT_S2 == {
        "stage2.words_per_level": {"1": 1, "2": 1, "3": 1, "4": 2},
        "stage2.level_pass_min_correct": {"1": 1, "2": 1, "3": 1, "4": 1},
        "stage2.nonword_items": 3,
        "stage2.nonword_pass_threshold": 0.15,
    }


def test_per_level_takes_one_number_or_a_level_by_level_mapping():
    assert sm.per_level(3, 2) == 3
    assert sm.per_level({"1": 1, "4": 2}, 4) == 2


def test_stage2_serves_each_levels_own_word_count():
    script = {**S1_PASS, "2A": "c", "2B": "c", "2C": "c", "2D": "wc", "2E": "cww"}
    r = run(script, make_cfg(SHORT_S2), until_stage=2)
    served = [(a.task_code, a.count, a.level) for a in r.served if a.task_code[0] == "2"]
    assert served == [("2A", 1, 1), ("2B", 1, 2), ("2C", 1, 3), ("2D", 2, 4), ("2E", 3, None)]
    assert r.leftover == {}
    # Level 4 passes with 1 of its 2 words; 4 of the 5 ladder words are right.
    done = r.completed(2)
    assert (done.outcome, done.detail["decoding_level"]) == (StageOutcome.PASS, 4)
    assert done.score == pytest.approx(4 / 5)


def test_a_level_of_one_word_is_failed_by_that_word():
    script = {**S1_PASS, "2A": "c", "2B": "w"}
    r = run(script, make_cfg(SHORT_S2), until_stage=2)
    done = r.completed(2)
    assert (done.outcome, done.detail["decoding_level"]) == (StageOutcome.FAIL, 1)
    assert r.leftover == {}
