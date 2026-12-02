"""Table-driven tests for the stage state machine (D2-2).

A scripted child answers whatever the machine serves: `script` maps a task code to the answers
the child gives to that task's items in the order they are served (core items first, then
extras). `c` correct, `w` wrong, `n` no response (scored wrong, reason no_response). Every
answer is scored, so an item is never served twice. Passage tasks (S3) take
`PassageMetrics`. If the machine serves something the script does not hold, the test fails, which
is how the early-exit rule is checked.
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
    ExtraReason,
    Finish,
    PassageMetrics,
    ServeExtraItems,
    ServeItems,
    StageComplete,
    StageResult,
    StopReason,
    next_action,
)
from app.config import load_config
from app.db.enums import ResponseStatus, StageOutcome

BASE = load_config()
ANSWERS = {
    "c": (ResponseStatus.SCORED, True, None),
    "w": (ResponseStatus.SCORED, False, None),
    "n": (ResponseStatus.SCORED, False, ScoreReason.NO_RESPONSE),
}
LEGACY_UNSCORABLE = ResponseStatus("unscorable")  # only in rows stored before ASM-2


def make_cfg(overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(BASE)
    for path, value in (overrides or {}).items():
        *parents, last = path.split(".")
        node = cfg
        for key in parents:
            node = node[key]
        node[last] = value
    return cfg


LOWER = {"borderline.resolve_by": "lower_level"}
THRESH = {"borderline.resolve_by": "threshold"}


def passage(correct: int, total: int = 100, wpm: float = 100, pauses: int = 0) -> PassageMetrics:
    return PassageMetrics(words_total=total, words_correct=correct, wpm=wpm, long_pauses=pauses)


def s1(n_correct: int, *, extras: str = "") -> dict:
    """Stage 1 script: the first `n_correct` of the 12 core items right, the rest wrong."""
    counts = BASE["stage1"]["item_counts"]
    script, left = {}, n_correct
    for task in BASE["stage1"]["task_order"]:
        k = min(left, counts[task])
        script[task] = "c" * k + "w" * (counts[task] - k)
        left -= k
    script["1D"] += extras
    return script


S1_PASS = s1(12)
L_PASS = {"2A": "ccc", "2B": "ccc", "2C": "ccc", "2D": "ccc"}
S2_PASS = {**L_PASS, "2E": "cccc"}
GOOD_PASSAGE = [passage(98, wpm=100)]  # 98%, 103% of the grade 3 benchmark (97)
S5_GOOD = "cccc"


def item(
    stage: int,
    task: str,
    status: ResponseStatus,
    correct: bool | None = None,
    pool: ItemPool = ItemPool.CORE,
    *,
    item_id: int,
    level: int | None = None,
    run_id: int | None = None,
    attempt: int = 1,
    reason: ScoreReason | None = None,
) -> ItemResult:
    return ItemResult(
        item_id=item_id,
        stage_run_id=run_id or stage * 10,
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

    @property
    def served_tasks(self) -> set[str]:
        return {a.task_code for a in self.actions if isinstance(a, ServeItems | ServeExtraItems)}


def run(
    script: dict,
    cfg: dict | None = None,
    grade: int = 3,
    stop_at=None,
    until_stage: int | None = None,
    mic_check_heard: bool | None = True,
) -> Run:
    cfg = cfg or BASE
    queues = {task: list(answers) for task, answers in script.items()}
    results: list[ItemResult] = []
    passages: list[PassageMetrics] = []
    stage_results: dict[int, StageResult] = {}
    actions: list = []

    def serve(
        task: str,
        count: int,
        level,
        pool: ItemPool,
        extra_for: int | None,
        replacement: bool = False,
    ) -> None:
        for _ in range(count):
            assert queues.get(task), f"script has no more answers for {task}"
            answer = queues[task].pop(0)
            if isinstance(answer, PassageMetrics):
                passages.append(
                    replace(answer, extra_for_stage=extra_for, is_replacement=replacement)
                )
            else:
                status, correct, reason = ANSWERS[answer]
                results.append(
                    item(
                        stage_of(task),
                        task,
                        status,
                        correct,
                        pool,
                        item_id=len(results) + 1,
                        level=level,
                        reason=reason,
                    )
                )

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
        if stop_at and isinstance(action, stop_at):
            return Run(actions, state)
        match action:
            case ServeItems():
                serve(action.task_code, action.count, action.level, ItemPool.CORE, None)
            case ServeExtraItems():
                replacement = action.reason is ExtraReason.REPLACEMENT
                pool = ItemPool.SPARE if replacement else ItemPool.EXTRA
                serve(
                    action.task_code,
                    action.count,
                    action.level,
                    pool,
                    action.stage,
                    replacement,
                )
            case StageComplete():
                reason = action.detail.get("reason")
                stage_results[action.stage] = StageResult(
                    action.outcome,
                    action.score,
                    action.borderline,
                    stop_reason=StopReason(reason) if reason else None,
                )
                if until_stage == action.stage:
                    return Run(actions, state)
            case Finish():
                return Run(actions, state)
    raise AssertionError("machine did not finish")


# ----------------------------------------------- blueprint-style consistency rules (helper)


def assert_consistent(decision: sm.Decision, stage_results: dict[int, StageResult], cfg) -> None:
    """Blueprint section 6, applied to a finished path."""
    d = decision
    c5 = cfg["stage5"]
    stored = {s: r.outcome for s, r in stage_results.items()}
    owns_comprehension = {c5["status_good"], c5["status_needs_support"]}

    # Stage 1 fail
    if d.reading_profile == "emerging_decoder":
        assert (d.stage_reached, d.failed_stage, d.decoding_level) == (1, 1, 0)
        assert d.comprehension_status == c5["status_not_assessed"]
        assert set(stored) == {1}  # nothing from stages 2-5
    # Independent reader (and only the independent reader) carries a comprehension value
    if d.reading_profile == "independent_reader":
        assert d.failed_stage is None and d.stage_reached == 5
        if stored[5] is StageOutcome.INSUFFICIENT_DATA:
            assert d.comprehension_status == c5["status_not_assessed"]
        else:
            assert d.comprehension_status in owns_comprehension
    else:
        assert d.comprehension_status == c5["status_not_assessed"]
    # Not enough evidence
    if d.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA:
        assert d.reading_profile is None
    else:
        assert d.reading_profile is not None
    # Stage bookkeeping
    assert d.stage_reached == max(stored)
    first_fail = next((s for s in range(1, 5) if stored.get(s) is StageOutcome.FAIL), None)
    assert d.failed_stage == first_fail
    # Ranges and copied values
    assert d.passage_level >= cfg["stage2"]["levels"][0]
    assert 0 <= d.decoding_level <= max(cfg["stage2"]["levels"])
    assert d.assessment_outcome in AssessmentOutcome
    assert d.borderline_decision == any(r.borderline for r in stage_results.values())
    for r in stage_results.values():
        assert r.score is None or 0.0 <= r.score <= 1.0


# ----------------------------------------------------------------- full paths to each result

PATHS = [
    pytest.param(
        "emerging_decoder",
        {**s1(6)},
        dict(
            profile="emerging_decoder", comp="not_assessed", dec=0, passage=1, reached=1, failed=1
        ),
        id="emerging_decoder",
    ),
    pytest.param(
        "developing_decoder",
        {**s1(11), "2A": "ccc", "2B": "cwc", "2C": "wwc"},
        dict(
            profile="developing_decoder", comp="not_assessed", dec=2, passage=2, reached=2, failed=2
        ),
        id="developing_decoder_ladder_stops_at_level_3",
    ),
    pytest.param(
        "developing_decoder",
        {**S1_PASS, **L_PASS, "2E": "cwww"},
        dict(
            profile="developing_decoder", comp="not_assessed", dec=4, passage=4, reached=2, failed=2
        ),
        id="developing_decoder_nonwords_low",
    ),
    pytest.param(
        "developing_reader",
        {**S1_PASS, **S2_PASS, "S3": [passage(80)]},
        dict(
            profile="developing_reader", comp="not_assessed", dec=4, passage=4, reached=3, failed=3
        ),
        id="developing_reader",
    ),
    pytest.param(
        "growing_fluency",
        {**S1_PASS, **S2_PASS, "S3": [passage(98, wpm=40)]},
        dict(profile="growing_fluency", comp="not_assessed", dec=4, passage=4, reached=4, failed=4),
        id="growing_fluency",
    ),
    pytest.param(
        "independent_good",
        {**S1_PASS, **S2_PASS, "S3": GOOD_PASSAGE, "S5": S5_GOOD},
        dict(
            profile="independent_reader",
            comp="good",
            dec=4,
            passage=4,
            reached=5,
            failed=None,
        ),
        id="independent_reader_good",
    ),
    pytest.param(
        "independent_support",
        {**S1_PASS, **S2_PASS, "S3": GOOD_PASSAGE, "S5": "ccww"},
        dict(
            profile="independent_reader",
            comp="needs_support",
            dec=4,
            passage=4,
            reached=5,
            failed=None,
        ),
        id="independent_reader_needs_support",
    ),
    pytest.param(
        "borderline_then_pass",
        {**s1(9, extras="cc"), **S2_PASS, "S3": GOOD_PASSAGE, "S5": "cccw"},
        dict(
            profile="independent_reader",
            comp="good",
            dec=4,
            passage=4,
            reached=5,
            failed=None,
        ),
        id="scenario_G_borderline_stage1_then_pass",
    ),
]


@pytest.mark.parametrize(("name", "script", "expected"), PATHS)
def test_full_path_gives_expected_decision(name, script, expected):
    r = run(script)
    d = r.decision
    assert d.reading_profile == expected["profile"]
    assert d.comprehension_status == expected["comp"]
    assert d.decoding_level == expected["dec"]
    assert d.passage_level == expected["passage"]
    assert d.stage_reached == expected["reached"]
    assert d.failed_stage == expected["failed"]


@pytest.mark.parametrize(("name", "script", "expected"), PATHS)
def test_every_path_satisfies_consistency_rules_and_exits_early(name, script, expected):
    r = run(script)
    assert_consistent(r.decision, r.state.stage_results, BASE)
    # Early exit: nothing from a later stage was ever served.
    assert all(stage_of(t) <= r.decision.stage_reached for t in r.served_tasks)
    # The same state always gives the same action.
    assert next_action(r.state, BASE) == next_action(r.state, BASE)


# ------------------------------------------------------------------------------ stage 1

TEN_ITEMS = {"stage1.item_counts": {"1A": 2, "1B": 2, "1C": 2, "1D": 2, "1E": 2}}
TWENTY_ITEMS = {"stage1.item_counts": {"1A": 4, "1B": 4, "1C": 4, "1D": 4, "1E": 4}}


def ranked(n_correct: int, counts: dict) -> dict:
    script, left = {}, n_correct
    for task, n in counts.items():
        k = min(left, n)
        script[task] = "c" * k + "w" * (n - k)
        left -= k
    return script


@pytest.mark.parametrize(
    ("n_correct", "expected"),
    [(6, StageOutcome.FAIL), (7, StageOutcome.PASS), (8, StageOutcome.PASS)],
    ids=["just_below", "exactly_at_pass_mark", "just_above"],
)
def test_stage1_against_the_pass_mark_without_a_zone(n_correct, expected):
    cfg = make_cfg({**TEN_ITEMS, "stage1.borderline_margin": 0.0})
    r = run(ranked(n_correct, cfg["stage1"]["item_counts"]), cfg, until_stage=1)
    assert r.stage_completes[0] == StageComplete(1, expected, n_correct / 10, False, False, {})


@pytest.mark.parametrize(
    ("n_correct", "extras_asked"),
    [(12, False), (13, True), (14, True), (15, True), (16, False)],
    ids=["60pct_fail", "65pct_lower_edge", "70pct", "75pct_upper_edge", "80pct_pass"],
)
def test_stage1_zone_edges_both_sides(n_correct, extras_asked):
    # 20 items; the 65-75% zone is 13 to 15 correct, edges included.
    cfg = make_cfg(TWENTY_ITEMS)
    script = ranked(n_correct, cfg["stage1"]["item_counts"])
    r = run(script, cfg, stop_at=(ServeExtraItems, StageComplete))
    assert isinstance(r.last, ServeExtraItems) is extras_asked
    if extras_asked:
        assert r.last == ServeExtraItems(1, "1D", 2)


def test_stage1_no_response_counts_as_wrong():
    # 10 right, 2 with no response: 10/12 = 83%. Leaving the 2 out (10/10) would be 100%.
    script = {"1A": "nn", "1B": "cc", "1C": "ccc", "1D": "ccc", "1E": "cc"}
    first = run(script, until_stage=1).stage_completes[0]
    assert first.outcome is StageOutcome.PASS
    assert first.score == pytest.approx(10 / 12)


def test_stage1_no_response_can_fail_the_stage():
    # 6 right, 6 with no response: 50%, below the check-again zone.
    script = {"1A": "nn", "1B": "nn", "1C": "ccn", "1D": "ccc", "1E": "cn"}
    r = run(script)
    assert r.stage_completes[0] == StageComplete(1, StageOutcome.FAIL, 0.5, False, False, {})
    assert r.decision.reading_profile == "emerging_decoder"


# ------------------------------------------- no speech at all: a technical stop, not a result


def _stopped(r: Run, stage: int, reason: StopReason) -> None:
    d = r.decision
    assert d.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA
    assert (d.reading_profile, d.failed_stage, d.stop_reason) == (None, None, reason)
    assert r.stage_completes[-1].stage == stage
    assert r.stage_completes[-1].outcome is StageOutcome.INSUFFICIENT_DATA


def test_a_silent_mic_check_stops_before_any_item_is_served():
    r = run({}, mic_check_heard=False)
    assert not r.served_tasks
    _stopped(r, 1, StopReason.SILENT_MIC_CHECK)


def test_a_mic_check_that_heard_anything_lets_stage1_run():
    r = run(S1_PASS, mic_check_heard=True, until_stage=1)
    assert r.stage_completes[0].outcome is StageOutcome.PASS
    assert run(S1_PASS, mic_check_heard=None, until_stage=1).stage_completes[0].outcome is (
        StageOutcome.PASS
    )


def test_the_silent_mic_check_rule_can_be_switched_off():
    cfg = make_cfg({"technical_stop.stop_on_silent_mic_check": False})
    r = run(S1_PASS, cfg, mic_check_heard=False, until_stage=1)
    assert r.stage_completes[0].outcome is StageOutcome.PASS


def test_stage1_with_no_response_at_all_is_a_technical_stop_not_a_placement():
    script = {t: "n" * n for t, n in BASE["stage1"]["item_counts"].items()}
    _stopped(run(script), 1, StopReason.NO_SPEECH)


def test_stage1_with_taps_answered_but_no_speech_is_a_technical_stop():
    # A dead microphone: every tap is answered, every spoken answer (1A, 1D) is silent.
    script = {"1A": "nn", "1B": "cc", "1C": "ccc", "1D": "nnn", "1E": "cc"}
    _stopped(run(script), 1, StopReason.NO_SPEECH)


def test_one_spoken_answer_with_speech_is_enough_to_place_the_child():
    # Wrong, but heard: the microphone works, so silence elsewhere is the child's answer.
    script = {"1A": "wn", "1B": "nn", "1C": "nnn", "1D": "nnn", "1E": "nn"}
    r = run(script)
    assert r.decision.assessment_outcome is AssessmentOutcome.STOPPED_AT_GATE
    assert (r.decision.reading_profile, r.decision.stop_reason) == ("emerging_decoder", None)


def test_stage2_with_no_speech_is_a_technical_stop():
    r = run({**S1_PASS, "2A": "nnn"})
    _stopped(r, 2, StopReason.NO_SPEECH)
    assert r.state.stage_results[1].outcome is StageOutcome.PASS


def test_stage3_with_a_silent_passage_is_a_technical_stop():
    silent = replace(passage(0), no_speech=True)
    _stopped(run({**S1_PASS, **S2_PASS, "S3": [silent]}), 3, StopReason.NO_SPEECH)


def test_the_no_speech_rule_can_be_switched_off():
    cfg = make_cfg({"technical_stop.stop_on_stage_without_speech": False})
    script = {t: "n" * n for t, n in BASE["stage1"]["item_counts"].items()}
    r = run(script, cfg)
    assert r.decision.assessment_outcome is AssessmentOutcome.STOPPED_AT_GATE
    assert (r.decision.reading_profile, r.decision.decoding_level) == ("emerging_decoder", 0)
    assert r.stage_completes[0].score == 0.0


def test_stage1_serves_core_items_task_by_task_in_config_order():
    r = run(S1_PASS, stop_at=StageComplete)
    served = [a for a in r.actions if isinstance(a, ServeItems)]
    counts = BASE["stage1"]["item_counts"]
    assert [(a.task_code, a.count) for a in served] == [
        (t, counts[t]) for t in BASE["stage1"]["task_order"]
    ]


# ----------------------------------------------------------------------- borderline rules


@pytest.mark.parametrize(
    ("extras", "lower_level", "threshold", "settled_in_zone"),
    [
        ("cc", StageOutcome.PASS, StageOutcome.PASS, False),  # 11/14 = 79%: above the zone
        ("ww", StageOutcome.FAIL, StageOutcome.FAIL, False),  # 9/14 = 64%: below the zone
        ("cw", StageOutcome.FAIL, StageOutcome.PASS, True),  # 10/14 = 71%: still inside the zone
    ],
    ids=["extras_then_pass", "extras_then_fail", "still_in_zone"],
)
def test_borderline_after_extras_for_both_resolve_by_settings(
    extras, lower_level, threshold, settled_in_zone
):
    # Core: 9 of 12 right (75%, inside the zone), so 2 extras are served, once.
    for overrides, expected in ((LOWER, lower_level), (THRESH, threshold)):
        r = run(s1(9, extras=extras), make_cfg(overrides), until_stage=1)
        extra_actions = [a for a in r.actions if isinstance(a, ServeExtraItems)]
        assert extra_actions == [ServeExtraItems(1, "1D", 2)]
        stage = r.stage_completes[0]
        assert stage.outcome is expected
        assert stage.borderline is settled_in_zone


def test_a_score_just_inside_the_zone_after_extras_differs_by_setting():
    lower = run(s1(9, extras="cw"), make_cfg(LOWER), until_stage=1).stage_completes[0]
    thresh = run(s1(9, extras="cw"), make_cfg(THRESH), until_stage=1).stage_completes[0]
    assert (lower.outcome, thresh.outcome) == (StageOutcome.FAIL, StageOutcome.PASS)


def test_unresolved_borderline_takes_the_lower_profile_and_flags_the_decision():
    r = run(s1(9, extras="cw"), make_cfg(LOWER))
    assert r.decision.reading_profile == "emerging_decoder"
    assert r.decision.borderline_decision is True


def test_extras_with_no_response_are_served_once_and_count_as_wrong():
    r = run(s1(9, extras="nn"), make_cfg(LOWER))
    extra_actions = [a for a in r.actions if isinstance(a, ServeExtraItems)]
    assert len(extra_actions) == 1
    assert r.stage_completes[0].score == pytest.approx(9 / 14)  # below the zone: a plain fail
    assert (r.decision.failed_stage, r.decision.borderline_decision) == (1, False)


def test_a_partly_answered_extra_round_only_asks_for_what_is_left():
    tasks = [t for t, n in BASE["stage1"]["item_counts"].items() for _ in range(n)]
    answers = [True] * 9 + [False] * 3
    results = [
        item(1, task, ResponseStatus.SCORED, correct, item_id=i)
        for i, (task, correct) in enumerate(zip(tasks, answers, strict=True))
    ]
    results.append(item(1, "1D", ResponseStatus.SCORED, False, ItemPool.EXTRA, item_id=99))
    # 9 of 13 right (69%) is still inside the zone, so the second extra is still wanted.
    state = AssessmentState(grade=3, results=tuple(results))
    assert next_action(state, BASE) == ServeExtraItems(1, "1D", 1)


# ------------------------------------------------------------------------------ stage 2


@pytest.mark.parametrize(
    ("ladder", "decoding_level"),
    [
        ({"2A": "cww"}, 0),
        ({"2A": "ccc", "2B": "wcw"}, 1),
        ({"2A": "ccc", "2B": "ccc", "2C": "wwc"}, 2),
    ],
    ids=["fail_level_1", "fail_level_2", "fail_level_3"],
)
def test_stage2_ladder_stops_at_first_failed_level_and_skips_nonwords(ladder, decoding_level):
    r = run({**S1_PASS, **ladder})
    d = r.decision
    assert (d.failed_stage, d.reading_profile) == (2, "developing_decoder")
    assert d.decoding_level == decoding_level
    assert "2E" not in r.served_tasks
    assert r.stage_completes[-1].detail == {"decoding_level": decoding_level}


def test_stage2_ladder_does_not_serve_levels_after_a_failure():
    r = run({**S1_PASS, "2A": "ccc", "2B": "ccc", "2C": "wwc"})
    assert r.served_tasks.isdisjoint({"2D", "2E", "S3", "S5"})


def test_stage2_level_is_passed_at_two_of_three():
    r = run({**S1_PASS, **S2_PASS, "2B": "cwc", "S3": GOOD_PASSAGE, "S5": S5_GOOD})
    assert r.decision.decoding_level == 4


def test_stage2_level_4_failed_after_level_3_passed_keeps_level_3():
    r = run({**S1_PASS, **L_PASS, "2D": "wwc", "2E": "cccc", "S3": GOOD_PASSAGE, "S5": S5_GOOD})
    d = r.decision
    assert d.reading_profile == "independent_reader"
    assert (d.decoding_level, d.passage_level) == (3, 3)
    assert (
        next(a for a in r.actions if isinstance(a, ServeItems) and a.task_code == "S3").level == 3
    )


NONWORDS_100 = {"stage2.nonword_items": 100, "stage2.borderline_margin": 0.0}


@pytest.mark.parametrize(
    ("correct", "expected"),
    [(49, StageOutcome.FAIL), (50, StageOutcome.PASS)],
    ids=["49_percent", "50_percent"],
)
def test_stage2_nonword_pass_mark_exactly(correct, expected):
    cfg = make_cfg(NONWORDS_100)
    script = {**S1_PASS, **L_PASS, "2E": "c" * correct + "w" * (100 - correct)}
    r = run(script, cfg, until_stage=2)
    assert r.stage_completes[1].outcome is expected


@pytest.mark.parametrize(
    ("nonwords", "expected_outcome", "extras_asked"),
    [
        ("cwww", StageOutcome.FAIL, False),
        ("ccww", StageOutcome.FAIL, True),
        ("cccw", StageOutcome.PASS, False),
    ],
    ids=["25pct", "50pct_is_inside_zone", "75pct"],
)
def test_stage2_nonword_zone_with_default_config(nonwords, expected_outcome, extras_asked):
    script = {**S1_PASS, **L_PASS, "2E": nonwords + "ww"}  # the 2 extras (if asked) are wrong
    r = run(script, until_stage=2)
    asked = any(isinstance(a, ServeExtraItems) for a in r.actions)
    assert asked is extras_asked
    assert r.stage_completes[1].outcome is expected_outcome


def test_stage2_nonword_extras_are_capped_by_the_reserve():
    r = run({**S1_PASS, **L_PASS, "2E": "ccwwcc"}, until_stage=2)
    extras = [a for a in r.actions if isinstance(a, ServeExtraItems)]
    assert extras == [ServeExtraItems(2, "2E", 2)]


def test_stage2_no_response_to_a_ladder_word_counts_as_wrong():
    r = run({**S1_PASS, "2A": "cnw"})
    assert (r.decision.failed_stage, r.decision.decoding_level) == (2, 0)
    assert not any(isinstance(a, ServeExtraItems) for a in r.actions)  # nothing is replaced


def test_stage2_a_level_is_still_passed_with_one_no_response():
    r = run({**S1_PASS, **S2_PASS, "2A": "cnc", "S3": GOOD_PASSAGE, "S5": S5_GOOD})
    assert r.decision.decoding_level == 4
    assert not any(isinstance(a, ServeExtraItems) for a in r.actions)


def test_stage2_every_level_is_decided_once_its_words_are_served():
    for words in ("ccc", "ccw", "cwc", "cww", "cnn", "ncn"):  # "nnn": see the technical stop
        r = run({**S1_PASS, "2A": words, **{t: "ccc" for t in ("2B", "2C", "2D")},
                 "2E": "cccc", "S3": GOOD_PASSAGE, "S5": S5_GOOD})
        assert r.decision.assessment_outcome is not AssessmentOutcome.INSUFFICIENT_DATA


def test_stage2_nonwords_can_still_be_served_after_a_failed_ladder_when_configured():
    cfg = make_cfg({"stage2.nonwords_after_failed_ladder": True})
    r = run({**S1_PASS, "2A": "www", "2E": "cccc"}, cfg)
    assert "2E" in r.served_tasks
    assert r.decision.failed_stage == 2 and r.decision.decoding_level == 0


# ------------------------------------------------------------------------------ stage 3


def stage3_script(*passages: PassageMetrics) -> dict:
    return {**S1_PASS, **S2_PASS, "S3": list(passages)}


@pytest.mark.parametrize(
    ("accuracy_words", "lower_level", "threshold"),
    [(899, StageOutcome.FAIL, StageOutcome.FAIL), (900, StageOutcome.FAIL, StageOutcome.PASS)],
    ids=["89.9_percent", "90_percent"],
)
def test_stage3_at_the_pass_mark_is_inside_the_zone(accuracy_words, lower_level, threshold):
    both = passage(accuracy_words, 1000)
    for overrides, expected in ((LOWER, lower_level), (THRESH, threshold)):
        r = run(stage3_script(both, both), make_cfg(overrides), until_stage=3)
        assert any(isinstance(a, ServeExtraItems) and a.stage == 3 for a in r.actions)
        stage = r.stage_completes[2]
        assert stage.outcome is expected and stage.borderline


@pytest.mark.parametrize(
    ("core", "extra", "expected"),
    [
        (passage(88, 100), passage(100, 100), None),  # 188/200 = 94%: still in the 85-95% zone
        (passage(44, 50), passage(100, 100), StageOutcome.PASS),  # 144/150 = 96%
        (passage(44, 50), passage(60, 100), StageOutcome.FAIL),  # 104/150 = 69%
    ],
    ids=["still_in_zone_lower_level_fails", "extra_pass", "extra_fail"],
)
def test_stage3_extra_passage_is_combined_with_the_first(core, extra, expected):
    r = run(stage3_script(core, extra), make_cfg(LOWER), until_stage=3)
    stage = r.stage_completes[2]
    assert stage.outcome is (expected or StageOutcome.FAIL)
    assert stage.borderline is (expected is None)


def test_stage3_clear_scores_get_no_extra_passage():
    for core, expected in ((passage(96), StageOutcome.PASS), (passage(80), StageOutcome.FAIL)):
        r = run(stage3_script(core), until_stage=3)
        assert r.stage_completes[2].outcome is expected
        assert not any(isinstance(a, ServeExtraItems) for a in r.actions)


def test_stage3_passage_level_follows_decoding_level():
    r = run({**S1_PASS, **L_PASS, "2D": "www", "2E": "cccc", "S3": [passage(80)]})
    s3 = next(a for a in r.actions if isinstance(a, ServeItems) and a.task_code == "S3")
    assert (s3.count, s3.level) == (1, 3)
    assert r.decision.passage_level == 3


# A passage with no words to measure. (A passage with no reading is scored as 0 of its words
# read, so it is usable; see the service.)
BAD_PASSAGE = PassageMetrics(0, 0, 0, 0)


def passage_requests(r: Run) -> list[tuple[int, ExtraReason]]:
    return [
        (a.stage, a.reason)
        for a in r.actions
        if isinstance(a, ServeExtraItems) and a.task_code == "S3"
    ]


def test_stage3_unusable_passage_is_replaced():
    r = run({**stage3_script(BAD_PASSAGE, passage(98)), "S5": S5_GOOD})
    assert passage_requests(r) == [(3, ExtraReason.REPLACEMENT)]
    assert r.decision.reading_profile == "independent_reader"


def test_stage3_is_insufficient_data_only_if_the_replacement_is_unusable_too():
    r = run(stage3_script(BAD_PASSAGE, BAD_PASSAGE))
    assert passage_requests(r) == [(3, ExtraReason.REPLACEMENT)]
    assert r.decision.assessment_outcome is AssessmentOutcome.INSUFFICIENT_DATA
    assert r.decision.failed_stage is None


def test_a_replacement_does_not_use_up_the_check_again_passage():
    script = {**stage3_script(BAD_PASSAGE, passage(90), passage(100)), "S5": S5_GOOD}
    r = run(script, make_cfg(THRESH))
    assert passage_requests(r)[:2] == [(3, ExtraReason.REPLACEMENT), (3, ExtraReason.BORDERLINE)]
    assert r.decision.reading_profile == "independent_reader"


def test_stage3_unusable_check_again_passage_is_replaced_not_counted_against_the_child():
    # 90% is inside the zone; the extra passage is noise; its replacement settles it (97%).
    script = stage3_script(passage(45, 50), BAD_PASSAGE, passage(100))
    r = run(script, make_cfg(LOWER), until_stage=3)
    assert passage_requests(r) == [(3, ExtraReason.BORDERLINE), (3, ExtraReason.REPLACEMENT)]
    assert r.stage_completes[2].outcome is StageOutcome.PASS


def test_stage4_unusable_check_again_passage_is_replaced():
    slow = passage(98, wpm=0.8 * 97)  # inside the stage 4 zone
    script = {**S1_PASS, **S2_PASS, "S3": [slow, BAD_PASSAGE, passage(98, wpm=130)]}
    r = run(script, make_cfg(LOWER), until_stage=4)
    assert passage_requests(r) == [(4, ExtraReason.BORDERLINE), (4, ExtraReason.REPLACEMENT)]
    assert r.stage_completes[3].outcome is StageOutcome.PASS


def test_no_more_passages_are_asked_for_than_the_session_allows():
    # Planned passage unusable, replacement in the stage 3 zone, then the check-again passage:
    # that is 3, so a stage 4 score in its zone is settled without a fourth passage.
    p = passage(90, wpm=0.8 * 97)
    r = run(stage3_script(BAD_PASSAGE, p, p), make_cfg(THRESH), until_stage=4)
    assert len(r.state.passages) == BASE["stage3"]["max_passages_per_session"]
    assert [stage for stage, _ in passage_requests(r)] == [3, 3]
    assert r.stage_completes[3].borderline


# ------------------------------------------------------------------------------ stage 4

BENCH_3 = 97  # grade 3 benchmark in the config


def stage4_script(wpm: float, pauses: int = 0, *, extra: PassageMetrics | None = None) -> dict:
    passages = [passage(98, wpm=wpm, pauses=pauses)] + ([extra] if extra else [])
    return {**S1_PASS, **S2_PASS, "S3": passages, "S5": S5_GOOD}


@pytest.mark.parametrize(
    ("fraction", "lower_level", "threshold"),
    [
        (0.79, StageOutcome.FAIL, StageOutcome.FAIL),
        (0.80, StageOutcome.FAIL, StageOutcome.PASS),
    ],
    ids=["79_percent_of_benchmark", "80_percent_of_benchmark"],
)
def test_stage4_speed_at_the_pass_mark_is_inside_the_zone(fraction, lower_level, threshold):
    wpm = round(fraction * BENCH_3, 6)
    for overrides, expected in ((LOWER, lower_level), (THRESH, threshold)):
        script = stage4_script(wpm, extra=passage(98, wpm=wpm))
        r = run(script, make_cfg(overrides), until_stage=4)
        assert any(isinstance(a, ServeExtraItems) and a.stage == 4 for a in r.actions)
        assert r.stage_completes[3].outcome is expected


def test_stage4_clear_speed_needs_no_extra_passage():
    r = run(stage4_script(wpm=100, pauses=BASE["stage4"]["max_long_pauses"]))
    assert r.decision.reading_profile == "independent_reader"
    assert not any(isinstance(a, ServeExtraItems) and a.stage == 4 for a in r.actions)


def test_stage4_too_many_long_pauses_gives_growing_fluency():
    r = run(stage4_script(wpm=100, pauses=BASE["stage4"]["max_long_pauses"] + 1))
    assert (r.decision.reading_profile, r.decision.failed_stage) == ("growing_fluency", 4)
    assert "S5" not in r.served_tasks


def test_stage4_extra_passage_is_a_separate_allowance_from_stage3():
    # Stage 3 borderline (extra passage) and stage 4 borderline (another extra passage).
    p = passage(90, 100, wpm=0.8 * BENCH_3)
    r = run({**S1_PASS, **S2_PASS, "S3": [p, p, p], "S5": S5_GOOD}, make_cfg(THRESH))
    extras = [a for a in r.actions if isinstance(a, ServeExtraItems)]
    assert [a.stage for a in extras] == [3, 4]
    assert r.decision.reading_profile == "independent_reader"


@pytest.mark.parametrize(("grade", "benchmark"), [(0, 29), (1, 29), (3, 97), (6, 145), (9, 145)])
def test_stage4_benchmark_uses_the_nearest_grade_in_the_table(grade, benchmark):
    assert sm._benchmark_wpm(grade, BASE["stage4"]) == benchmark


def test_stage4_uses_the_childs_grade():
    script = stage4_script(wpm=100)
    assert run(script, grade=3).decision.reading_profile == "independent_reader"
    assert run(script, grade=6).decision.reading_profile == "growing_fluency"  # 100 < 80% of 145


# ------------------------------------------------------------------------------ stage 5


@pytest.mark.parametrize(
    ("answers", "status"),
    [
        ("cccc", "good"),
        ("cccw", "good"),
        ("ccww", "needs_support"),
        ("cwww", "needs_support"),
        ("cccn", "good"),  # no response is wrong; 3 of 4 is still good
        ("ccnn", "needs_support"),  # 2 right, 2 with no response
        ("nnnn", "needs_support"),  # no response at all
    ],
)
def test_stage5_comprehension_status(answers, status):
    r = run({**stage4_script(100), "S5": answers})
    d = r.decision
    assert d.reading_profile == "independent_reader"  # stage 5 never changes the level
    assert d.comprehension_status == status
    assert d.failed_stage is None
    assert not [a for a in r.actions if isinstance(a, ServeExtraItems) and a.stage == 5]


def test_stage5_serves_the_configured_number_of_questions_at_the_passage_level():
    r = run(stage4_script(100))
    served = [a for a in r.actions if isinstance(a, ServeItems) and a.task_code == "S5"]
    assert served == [ServeItems("S5", BASE["stage5"]["questions"], 4)]


# --------------------------------------------------------------------------- config rules


def test_invalid_resolve_by_is_rejected():
    with pytest.raises(ValueError, match="resolve_by"):
        next_action(AssessmentState(grade=3), make_cfg({"borderline.resolve_by": "round_up"}))


def test_changing_a_config_number_changes_the_behaviour():
    cfg = make_cfg({"stage1.pass_threshold": 0.95, "stage1.borderline_margin": 0.0})
    assert run(s1(11), cfg).decision.failed_stage == 1  # 11/12 = 92% < 95%
    assert run(s1(11), until_stage=1).stage_completes[0].outcome is StageOutcome.PASS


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


def test_stage2_no_response_to_every_nonword_fails_the_stage():
    r = run({**S1_PASS, **L_PASS, "2E": "nnnn"})
    assert r.decision.assessment_outcome is AssessmentOutcome.STOPPED_AT_GATE
    assert (r.decision.stage_reached, r.decision.failed_stage) == (2, 2)
    assert r.decision.decoding_level == 4  # the ladder result stands


# ------------------------------------------------- stage scores as the blueprint defines them


def test_stage2_score_is_the_share_of_ladder_words_correct_not_the_nonword_score():
    # Blueprint 4.1: S2 score = ladder words correct / attempted. 11 of 12 here; nonwords 3 of 4.
    script = {**S1_PASS, **L_PASS, "2D": "ccw", "2E": "cccw"}
    stage2 = run(script, until_stage=2).stage_completes[1]
    assert stage2.score == pytest.approx(11 / 12)
    assert stage2.detail["nonword_score"] == 0.75


def test_stage4_score_is_capped_at_one_and_the_raw_ratio_is_kept():
    stage4 = run(stage4_script(wpm=200), until_stage=4).stage_completes[3]
    assert stage4.score == 1.0
    assert stage4.detail["wpm_ratio"] == pytest.approx(200 / BENCH_3)


def test_extra_items_used_is_reported_per_stage():
    r = run(s1(9, extras="cc") | S2_PASS | {"S3": GOOD_PASSAGE, "S5": S5_GOOD})
    flags = {c.stage: c.extra_items_used for c in r.stage_completes}
    assert flags == {1: True, 2: False, 3: False, 4: False, 5: False}


def test_comprehension_is_not_assessed_for_every_level_below_independent_reader():
    for _, script, _ in (p.values[:3] for p in PATHS):
        d = run(script).decision
        if d.reading_profile != "independent_reader":
            assert d.comprehension_status == "not_assessed"


# ------------------------------------------- every answer scored; rows stored before ASM-2


@pytest.mark.parametrize(
    ("nonwords", "outcome"),
    [("cnnn", StageOutcome.FAIL), ("ccnn", StageOutcome.FAIL), ("cccn", StageOutcome.PASS)],
    ids=["one_right", "two_right_extras_wrong", "three_right"],
)
def test_stage2_nonwords_with_no_response_count_as_wrong(nonwords, outcome):
    r = run({**S1_PASS, **L_PASS, "2E": nonwords + "ww"}, until_stage=2)
    assert r.stage_completes[1].outcome is outcome


def test_a_failed_ladder_stays_a_fail_when_no_nonword_is_answered():
    cfg = make_cfg({"stage2.nonwords_after_failed_ladder": True})
    r = run({**S1_PASS, "2A": "www", "2E": "nnnn"}, cfg)
    assert r.decision.failed_stage == 2


@pytest.mark.parametrize(("name", "script", "expected"), PATHS)
def test_no_item_is_ever_served_twice(name, script, expected):
    r = run(script)
    ids = [x.item_id for x in r.state.results]
    assert len(ids) == len(set(ids))
    assert {x.attempt_no for x in r.state.results} <= {1}
    assert {x.status for x in r.state.results} <= {ResponseStatus.SCORED}


def test_an_old_unscored_row_and_its_retry_count_once():
    first = item(1, "1A", LEGACY_UNSCORABLE, item_id=1)
    second = item(1, "1A", ResponseStatus.SCORED, True, item_id=1, attempt=2)
    state = AssessmentState(grade=3, results=(first, second))
    assert state.results_for(1) == [second]
    assert next_action(state, BASE) == ServeItems("1A", 1)


def test_a_stage1_of_only_old_unscored_rows_is_insufficient_data():
    rows = [
        item(1, t, LEGACY_UNSCORABLE, item_id=10 * i + k)
        for i, (t, n) in enumerate(BASE["stage1"]["item_counts"].items())
        for k in range(n)
    ]
    action = next_action(AssessmentState(grade=3, results=tuple(rows)), BASE)
    assert action == StageComplete(1, StageOutcome.INSUFFICIENT_DATA)
