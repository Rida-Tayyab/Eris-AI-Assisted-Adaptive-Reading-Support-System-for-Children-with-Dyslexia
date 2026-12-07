"""EVAL-4: SIMULATION comparing the "adaptive" and "fixed" intervention policies on the
synthetic learners of eris_intervention/simulation.py. No child data is read or involved.

    python scripts/simulate_policy_comparison.py            # print the report
    python scripts/simulate_policy_comparison.py --write    # also save docs/eval-4-simulation.md

The loop is the one in tests/test_vertical_slice.py: pick, observe, learn, one error type at a
time. Every run is seeded, so the same code gives the same report.
"""
from __future__ import annotations

import argparse
import random
from pathlib import Path
from statistics import fmean

from eris_intervention.candidates import generate_candidates
from eris_intervention.eligibility import ELIGIBLE_INTERVENTIONS
from eris_intervention.engine import LEARNING_RATE, on_error_detected, on_recovery_observed
from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.selector import (
    DEFAULT_EPSILON,
    select_fixed_intervention,
    select_intervention,
)
from eris_intervention.session_bridge import COUNT_ONLY_BELOW_THRESHOLD, DISABLED_ERROR_TYPES
from eris_intervention.simulation import scenario_strong_responder, scenario_weak_responder
from eris_intervention.types import POLICIES, POLICY_ADAPTIVE, POLICY_FIXED, new_learner_state

SCENARIOS = {
    "strong_responder": scenario_strong_responder,
    "weak_responder": scenario_weak_responder,
}
HORIZONS = (5, 10, 20, 50, 100, 400)  # trials of ONE error type
SEEDS = 200
REPORT = Path(__file__).resolve().parents[1] / "docs" / "eval-4-simulation.md"
LABEL = "SIMULATION (synthetic learners, no child data)"


def run_once(scenario: str, error_type: str, policy: str, horizons, seed: int) -> dict:
    """One synthetic learner, one policy. Returns {horizon: metrics over the first N trials}.

    The learner's and the selector's randomness are separate, and the learner's is seeded the
    same for both policies: trial k gets the same luck whichever intervention was picked."""
    learner = SCENARIOS[scenario](rng=random.Random(f"{seed}:learner"))
    select_rng = random.Random(f"{seed}:select")
    state, matrix = new_learner_state(), new_learner_matrix(build_shared_matrix())
    truth = learner.true_effectiveness[error_type]
    candidates = generate_candidates(error_type)
    best = max(candidates, key=truth.__getitem__)

    picks, rewards, out = [], [], {}
    for trial in range(1, max(horizons) + 1):
        pick = on_error_detected(
            state, matrix, error_type, f"sim_{trial}",
            epsilon=DEFAULT_EPSILON, rng=select_rng, policy=policy,
        )
        recurred = learner.observe_recovery(error_type, pick)
        on_recovery_observed(state, matrix, error_type, f"sim_{trial}", recurred, policy=policy)
        picks.append(pick)
        rewards.append(state["intervention_history"][-1]["reward"])
        if trial in horizons:
            late = picks[-max(1, trial // 4):]
            # What the policy would pick now with no exploration.
            settled = (
                select_fixed_intervention(error_type) if policy == POLICY_FIXED
                else select_intervention(
                    error_type, matrix, epsilon=0.0, rng=random.Random(f"{seed}:{trial}"))
            )
            out[trial] = {
                "trials": len(rewards),
                "recovery": fmean(rewards),
                "late_best_share": late.count(best) / len(late),
                "settled_on_best": float(settled == best),
            }
    return out


def _percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[round(share * (len(ordered) - 1))]


def informative_cases() -> tuple[list[tuple[str, str]], list[str]]:
    """(scenario, error type) pairs where the learner has a best intervention, and the error
    types where every intervention works equally well, so no policy can do better."""
    cases, flat = [], []
    for error_type in ELIGIBLE_INTERVENTIONS:
        differs = False
        for scenario, build in SCENARIOS.items():
            truth = build().true_effectiveness[error_type]
            if len({truth[c] for c in generate_candidates(error_type)}) > 1:
                cases.append((scenario, error_type))
                differs = True
        if not differs:
            flat.append(error_type)
    return cases, flat


def compare(horizons=HORIZONS, seeds: int = SEEDS) -> list[dict]:
    rows = []
    for scenario, error_type in informative_cases()[0]:
        truth = SCENARIOS[scenario]().true_effectiveness[error_type]
        candidates = generate_candidates(error_type)
        fixed_pick = select_fixed_intervention(error_type)
        runs = {
            policy: [run_once(scenario, error_type, policy, horizons, s) for s in range(seeds)]
            for policy in POLICIES
        }
        for horizon in horizons:
            row = {
                "scenario": scenario, "error_type": error_type, "horizon": horizon,
                "fixed_pick": fixed_pick, "best": max(candidates, key=truth.__getitem__),
                "fixed_is_right": truth[fixed_pick] == max(truth[c] for c in candidates),
            }
            for policy in POLICIES:
                results = [run[horizon] for run in runs[policy]]
                recovery = [r["recovery"] for r in results]
                row[policy] = {
                    "trials": results[0]["trials"],
                    "recovery": fmean(recovery),
                    "p5": _percentile(recovery, 0.05),
                    "p95": _percentile(recovery, 0.95),
                    "late_best_share": fmean(r["late_best_share"] for r in results),
                    "settled_on_best": fmean(r["settled_on_best"] for r in results),
                }
            rows.append(row)
    return rows


def _live_status(error_type: str) -> str:
    if error_type in DISABLED_ERROR_TYPES:
        return "no (disabled)"
    if error_type in COUNT_ONLY_BELOW_THRESHOLD:
        return "no (marked for review, only counted)"
    return "yes"


def _table(header: list[str], body: list[list[str]]) -> list[str]:
    lines = [header, ["---"] * len(header), *body]
    return [f"| {' | '.join(line)} |" for line in lines] + [""]


def _pct(value: float) -> str:
    return f"{100 * value:.1f}%"


def _points(value: float) -> str:
    return f"{100 * value:+.1f}"


def render(rows: list[dict], seeds: int) -> str:
    horizons = sorted({r["horizon"] for r in rows})
    flat = informative_cases()[1]
    out = [
        f"# {LABEL}: adaptive vs. fixed policy (EVAL-4)",
        "",
        "> **This is a simulation. It is not a result from real children, and must not be "
        "presented as one.** The learners are made-up probability tables "
        "(`eris_intervention/simulation.py`). The outcome follows from the values written into "
        "them: it shows how the two policies behave under those assumptions, not whether "
        "either one helps a child.",
        "",
        "## Setup",
        "",
        f"- Policies: `adaptive` (epsilon-greedy, epsilon {DEFAULT_EPSILON}, learning rate "
        f"{LEARNING_RATE}, starting from the shared evidence priors) and `fixed` (always the "
        "top-ranked intervention).",
        f"- {seeds} seeded runs (seeds 0 to {seeds - 1}) per learner, error type and policy; the "
        "same learner seeds under both policies.",
        f"- Session lengths: {', '.join(map(str, horizons))} trials of one error type.",
        "- Recovery rate: share of trials where the error did not come back.",
        "- Reproduce: `python scripts/simulate_policy_comparison.py --write`",
        "",
        "## Summary: simulated recovery rate",
        "",
        "Grouped by whether the fixed pick happens to be the synthetic learner's best "
        "intervention. Differences are adaptive minus fixed, in percentage points.",
        "",
    ]
    # No pooled figure: it would only reflect how many cases fall in each group.
    groups = [("Fixed pick is the best one", True), ("Fixed pick is not the best one", False)]
    body = []
    for name, wanted in groups:
        for horizon in horizons:
            chosen = [r for r in rows if r["horizon"] == horizon and r["fixed_is_right"] == wanted]
            adaptive = fmean(r[POLICY_ADAPTIVE]["recovery"] for r in chosen)
            fixed = fmean(r[POLICY_FIXED]["recovery"] for r in chosen)
            cases = len(chosen)
            body.append([name, str(horizon), str(cases), _pct(adaptive), _pct(fixed),
                         _points(adaptive - fixed)])
    out += _table(["Simulated group", "Trials", "Cases", "Adaptive (sim.)", "Fixed (sim.)",
                   "Difference"], body)
    live_types = sorted({r["error_type"] for r in rows if _live_status(r["error_type"]) == "yes"})
    gaps = []
    for error_type in live_types:
        for wanted, when in ((False, "is not the best"), (True, "is the best")):
            values = [r[POLICY_ADAPTIVE]["recovery"] - r[POLICY_FIXED]["recovery"] for r in rows
                      if r["error_type"] == error_type and r["fixed_is_right"] == wanted]
            gaps.append(f"{_points(min(values))} to {_points(max(values))} points where the "
                        f"fixed pick {when} ({error_type}, simulated)")
    out += [
        "**Only these error types both show a difference and trigger an intervention in live "
        f"sessions today: {', '.join(f'`{e}`' for e in live_types)}.** The table above also "
        "averages types the product does not act on. For the live ones, adaptive minus fixed "
        f"over all session lengths is {'; and '.join(gaps)}.",
        "",
        "## Each case: simulated recovery rate",
        "",
        "Mean over runs, with the 5th to 95th percentile of single runs.",
        "",
    ]
    body = [
        [r["error_type"], _live_status(r["error_type"]), r["scenario"],
         "yes" if r["fixed_is_right"] else "no", str(r["horizon"]),
         *(f"{_pct(r[p]['recovery'])} ({_pct(r[p]['p5'])} to {_pct(r[p]['p95'])})"
           for p in (POLICY_ADAPTIVE, POLICY_FIXED)),
         _points(r[POLICY_ADAPTIVE]["recovery"] - r[POLICY_FIXED]["recovery"])]
        for r in rows
    ]
    out += _table(["Error type (sim.)", "Triggered live?", "Synthetic learner", "Fixed pick best?",
                   "Trials", "Adaptive (sim.)", "Fixed (sim.)", "Difference"], body)
    out += [
        "## Each case: simulated convergence to the learner's hidden best intervention",
        "",
        "\"Late picks\": share of the last quarter of trials that used the best intervention. "
        "\"Settled\": share of runs whose pick with no exploration is the best one. The fixed "
        "policy cannot converge: it is 100% or 0% from the first trial. Because adaptive keeps "
        "exploring, its late picks cannot be expected to reach 100%: the most it can average is "
        "90% with two interventions, 87% with three and 85% with four.",
        "",
    ]
    body = [
        [r["error_type"], r["scenario"], r["best"], r["fixed_pick"], str(r["horizon"]),
         _pct(r[POLICY_ADAPTIVE]["late_best_share"]), _pct(r[POLICY_ADAPTIVE]["settled_on_best"]),
         _pct(r[POLICY_FIXED]["late_best_share"])]
        for r in rows
    ]
    out += _table(["Error type (sim.)", "Synthetic learner", "Hidden best", "Fixed pick", "Trials",
                   "Adaptive late picks (sim.)", "Adaptive settled (sim.)",
                   "Fixed late picks (sim.)"], body)
    out += [
        "## What this does not cover",
        "",
        f"- No signal for {', '.join(f'`{e}`' for e in flat)}: both synthetic learners respond "
        "equally to every intervention, so these are left out.",
        "- The scenario names describe the original evidence ranking. The team has since ranked "
        "`syllable_highlight` first for `phonological_substitution`, so for that error type the "
        "fixed pick suits `weak_responder` and not `strong_responder`.",
        "- The gaps written into the synthetic learners are very large (the best intervention "
        "works 75% to 85% of the time, the others 15% to 30%). That makes the best one easy to "
        "find. Smaller differences would be harder to find and worth less, so do not read the "
        "trial counts or the size of adaptive's gain as expectations for children.",
        "- Each synthetic learner's response never changes, trials are independent, and one error "
        "type is run at a time. There is no fatigue, practice effect, unclear detection or "
        "session boundary.",
        "- Recovery here is one immediate draw per trial. In the product it is judged over a "
        "recovery window of later segments, so these numbers are not comparable with real ones.",
        "- Reading speed and accuracy are not simulated.",
        "",
        "## Real-data result (EVAL-3)",
        "",
        "**Not available yet.** EVAL-3's per-arm results from stored sessions are to be reported "
        "beside this simulation when they exist. This simulation does not replace them.",
        "",
    ]
    return "\n".join(out)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=f"{LABEL}: adaptive vs. fixed policy.")
    parser.add_argument("--write", action="store_true", help=f"also save {REPORT.name} in docs/")
    args = parser.parse_args(argv)
    report = render(compare(), SEEDS)
    print(report)
    if args.write:
        REPORT.write_text(report, encoding="utf-8", newline="\n")
        print(f"{LABEL}: saved {REPORT}")


if __name__ == "__main__":
    main()
