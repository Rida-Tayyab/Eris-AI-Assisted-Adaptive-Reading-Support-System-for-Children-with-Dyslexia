"""EVAL-4: the simulated adaptive-vs-fixed comparison (scripts/simulate_policy_comparison.py)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "simulate_policy_comparison", ROOT / "scripts" / "simulate_policy_comparison.py"
)
sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sim)

HORIZONS, SEEDS = (8, 40), 5


def test_both_policies_run_the_same_trials_and_the_result_is_repeatable():
    rows = sim.compare(HORIZONS, SEEDS)
    assert rows == sim.compare(HORIZONS, SEEDS)
    for row in rows:
        assert row["adaptive"]["trials"] == row["fixed"]["trials"] == row["horizon"]
        # Fixed never changes its pick: it is the best one always or never.
        expected = 1.0 if row["fixed_is_right"] else 0.0
        assert row["fixed"]["late_best_share"] == row["fixed"]["settled_on_best"] == expected


def test_learners_get_the_same_luck_under_both_policies():
    """Where every intervention works equally well, the two policies still pick differently,
    so their recovery is identical only if trial k gets the same random draw under both."""
    flat = sim.informative_cases()[1]
    assert flat == ["visual_reversal", "repetition", "omission"]
    for error_type in flat:
        runs = [sim.run_once("strong_responder", error_type, p, (30,), 3) for p in sim.POLICIES]
        assert runs[0][30]["recovery"] == runs[1][30]["recovery"], error_type


def test_the_report_cannot_be_mistaken_for_a_result_from_children():
    report = sim.render(sim.compare(HORIZONS, SEEDS), SEEDS)
    assert report.startswith("# SIMULATION (synthetic learners, no child data)")
    assert "It is not a result from real children" in report
    assert "**Not available yet.**" in report  # EVAL-3's real-data result has its own place
    # Every results table says it is simulated, so a copied table keeps its label.
    headers = [line for line in report.splitlines()
               if line.startswith("|") and "Trials" in line]
    assert len(headers) == 3
    assert all("(sim.)" in line or "Simulated" in line for line in headers)


def test_the_saved_report_matches_the_code():
    """A change to the policies, priors or synthetic learners must regenerate the report:
    python scripts/simulate_policy_comparison.py --write"""
    saved = (ROOT / "docs" / "eval-4-simulation.md").read_text(encoding="utf-8")
    assert saved == sim.render(sim.compare(), sim.SEEDS)
