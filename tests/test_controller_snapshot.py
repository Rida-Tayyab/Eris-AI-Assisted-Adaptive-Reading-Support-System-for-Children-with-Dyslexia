"""tests/test_controller_snapshot.py - SCRUM-129 layer 1: pure-Python persistence round trip.

No database. A populated LearnerState + EffectivenessMatrix + InterventionController is
round-tripped through JSON (the form the database will store), restored into fresh
objects, and must then behave IDENTICALLY to the original on the same later input.
Layer 2 (backend/app persistence against real Postgres tables) builds on this.
"""
import json
import random

import pytest

from eris_intervention.matrix import build_shared_matrix, new_learner_matrix
from eris_intervention.session_bridge import SNAPSHOT_VERSION, InterventionController
from eris_intervention.types import new_learner_state


def _err(error_type, word="w", reliability="medium"):
    return {"type": error_type, "word": word, "reliability": reliability}


def _seg(sid, errors):
    return {"segment_id": sid, "candidate_errors": errors}


def _json_roundtrip(obj):
    return json.loads(json.dumps(obj))


# Drives every kind of history outcome and every piece of controller state.
HISTORY_SEGMENTS = [
    _seg("s1", [_err("repetition"), _err("omission")]),            # 2 triggered (cap 2)
    _seg("s2", [_err("repetition")]),                               # repetition recurred
    _seg("s3", [_err("omission", reliability="low"),                # omission inconclusive
                _err("visual_reversal", reliability="candidate")]), # count-only
    _seg("s4", []),                                                 # window counts down
    _seg("s5", [_err("phonological_substitution", reliability="high")]),
    _seg("s6", []),                                                 # pending mid-window
]
LATER_SEGMENTS = [
    _seg("s7", [_err("phonological_substitution"), _err("repetition")]),
    _seg("s8", [_err("omission", reliability="high")]),
    _seg("s9", []),
    _seg("s10", [_err("repetition", reliability="low")]),
    _seg("s11", [_err("whole_word_guessing", reliability="candidate"), _err("omission")]),
]


def _populated():
    state = new_learner_state()
    state["skill_profile"].update({"letter_sound": 0.3, "blending": 0.7})
    matrix = new_learner_matrix(build_shared_matrix())
    controller = InterventionController(
        state, matrix, epsilon=0.3, recovery_window_segments=3, rng=random.Random(0),
        max_interventions_per_segment=2,
        priority_weights={"skill_weakness": 0.5, "session_evidence": 0.3,
                          "reliability": 0.2, "severity": 0.0},
    )
    for seg in HISTORY_SEGMENTS:
        controller.on_segment_done(seg)
    return controller


def _restored_copy(controller, rng):
    """What the backend will do: store snapshot + learner state + matrix as JSON, reload."""
    return InterventionController.restore(
        _json_roundtrip(controller.snapshot()),
        _json_roundtrip(controller.learner_state),
        _json_roundtrip(controller.learner_matrix),
        rng=rng,
    )


def test_populated_session_exercises_every_kind_of_state():
    """Guard: the fixture really contains what the round trip claims to preserve."""
    c = _populated()
    outcomes = {r["outcome"] for r in c.learner_state["intervention_history"]}
    assert {"pending", "resolved", "inconclusive"} <= outcomes
    assert c._pending and any(p["segments_waited"] > 0 for p in c._pending)
    assert c.unresolved_counts["inconclusive"] >= 1
    assert c._segments_seen == len(HISTORY_SEGMENTS) and c._type_segment_counts
    assert c.learner_state["error_profile"]["visual_reversal"] >= 1


def test_restored_controller_behaves_identically_on_later_segments():
    original = _populated()
    original.rng = random.Random(99)
    restored = _restored_copy(original, rng=random.Random(99))

    assert restored.snapshot() == original.snapshot()
    for seg in LATER_SEGMENTS:
        out_a = original.on_segment_done(seg)
        out_b = restored.on_segment_done(seg)
        assert out_a == out_b, seg["segment_id"]
        assert restored.learner_state == original.learner_state, seg["segment_id"]
        assert restored.learner_matrix == original.learner_matrix, seg["segment_id"]
        assert restored.snapshot() == original.snapshot(), seg["segment_id"]

    assert restored.close() == original.close()
    assert restored.learner_state == original.learner_state
    # After close() nothing is left pending; all three end states occurred.
    outcomes = {r["outcome"] for r in restored.learner_state["intervention_history"]}
    assert outcomes == {"resolved", "inconclusive", "session_ended"}


def test_history_outcomes_and_rewards_survive_json_exactly():
    c = _populated()
    restored = _restored_copy(c, rng=None)
    assert restored.learner_state["intervention_history"] == c.learner_state["intervention_history"]
    for r in restored.learner_state["intervention_history"]:
        assert (r["reward"] is not None) == (r["outcome"] == "resolved"), r


def test_closed_controller_round_trips_as_closed():
    c = _populated()
    counts = c.close()
    restored = _restored_copy(c, rng=None)
    assert restored.snapshot() == c.snapshot()
    # Must already be closed on restore - checked BEFORE calling close() on it, since
    # close() would set the flag itself and hide a restore that dropped it.
    with pytest.raises(RuntimeError):
        restored.on_segment_done(_seg("late", [_err("repetition")]))
    assert restored.close() == counts          # idempotent, nothing re-closed


def test_restore_uses_snapshot_settings_not_current_config():
    """The project config says cap 1; the session was started with cap 2 - a resumed
    session must keep cap 2."""
    restored = _restored_copy(_populated(), rng=None)
    assert restored.max_interventions_per_segment == 2
    assert restored.priority_weights == {"skill_weakness": 0.5, "session_evidence": 0.3,
                                         "reliability": 0.2, "severity": 0.0}
    assert (restored.epsilon, restored.recovery_window_segments) == (0.3, 3)


def test_snapshot_is_an_independent_copy():
    c = _populated()
    snap = c.snapshot()
    snap["state"]["pending"].clear()
    snap["state"]["type_segment_counts"]["repetition"] = 999
    assert c._pending and c._type_segment_counts.get("repetition") != 999

    snap = c.snapshot()
    c.on_segment_done(LATER_SEGMENTS[0])
    assert snap["state"]["segments_seen"] == len(HISTORY_SEGMENTS)


def test_snapshot_is_json_serializable_and_versioned():
    snap = _populated().snapshot()
    assert _json_roundtrip(snap) == snap
    assert snap["version"] == SNAPSHOT_VERSION


@pytest.mark.parametrize("break_it", [
    lambda s: s.update(version=SNAPSHOT_VERSION + 1),
    lambda s: s.pop("state"),
    lambda s: s["settings"].update(unexpected_setting=1),
    lambda s: s["state"]["pending"].append({"error_type": "repetition"}),
    lambda s: s["state"]["unresolved_counts"].pop("inconclusive"),
    lambda s: s["state"].pop("segments_seen"),
])
def test_malformed_snapshot_raises(break_it):
    snap = _populated().snapshot()
    break_it(snap)
    with pytest.raises(ValueError):
        InterventionController.restore(snap, new_learner_state(),
                                       new_learner_matrix(build_shared_matrix()))
