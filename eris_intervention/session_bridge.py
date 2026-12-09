"""eris_intervention/session_bridge.py - SCRUM-107 Phase 1-3: the live-session wiring
Kiro's investigation found was still missing (the "recovery tracker" - everything else
turned out to already exist in eris/pipeline.py and eris/service.py).

This is the thing you pass as `on_segment_done` to eris.service.start_session(). It:
  1. Checks whether any PENDING intervention (one we triggered on an earlier segment)
     has now recurred or recovered, and calls on_recovery_observed() for it.
  2. Looks at this segment's NEW errors and calls on_error_detected() for each one,
     remembering it as pending for step 1 to resolve later.

Two real decisions got made here that the team should confirm, not just inherit
silently - both are called out below and in DECISIONS_MADE.

DECISION 1 - phonological_omission has no home. Kiro's investigation confirmed the
classifier emits 7 raw error type strings (phonological_substitution,
phonological_omission, visual_reversal, whole_word_guessing, hesitation, repetition,
omission), but this module's taxonomy (proposal Section 5.1.3, eligibility.py) only has
ONE phonological bucket. Until the team decides whether omission deserves its own
intervention category (its own row in the evidence table, its own eligible
interventions), it gets folded into "phonological_substitution" here. This is a
judgment call, not a confirmed design decision - see ERROR_TYPE_NORMALIZATION below.

DECISION 2 - reliability filtering. Kiro's report recommended not triggering
interventions on "low" reliability detections. Default here is "medium" and above
(medium/high pass; low and candidate are filtered out) - configurable via
min_reliability, but the default is a judgment call worth the team's sign-off, not a
spec they handed us.

RECURRENCE uses the same threshold, with three outcomes for a pending intervention:
  - its error type reappears at or above min_reliability -> recurred (reward 0.0).
  - it reappears ONLY below min_reliability -> INCONCLUSIVE: the record is closed with
    outcome "inconclusive" and nothing is scored or updated. "No reliable evidence it
    recurred" is not the same as "reliable evidence it did not recur" - and
    low-reliability detections likely cluster on the children whose speech is hardest
    for the ASR, so scoring them as success would bias exactly those children's
    Q-values upward.
  - it does not reappear at all -> the recovery-window countdown below, unchanged.

SESSION END - call close() when the reading session ends. Any intervention whose recovery
window is still open is closed with outcome "session_ended": not scored as success or
failure (we never got to observe it), but recorded and counted instead of being left as
an unexplained reward=None. close() logs how many this happened to, and the controller
keeps per-session counts of both unresolved outcomes in `unresolved_counts`.

COUNTING IS NOT GATED ON RELIABILITY for visual_reversal and whole_word_guessing. The
pipeline always emits these two as reliability "candidate" (the classifier says they
always require review), so under the default threshold they never trigger an
intervention - and we have no human review step yet, so auto-triggering on them is a
team/product decision, not a default. They are still COUNTED in error_profile every
time they are detected (see COUNT_ONLY_BELOW_THRESHOLD below), so the error profile
reflects them even while intervention on them is held back.

RECOVERY WINDOW - the MVP definition of "did it recur" is deliberately the simplest
one: did the SAME error_type appear again in the very next segment processed after the
intervention (recovery_window_segments=1 by default)? That is almost certainly too
short for real reading sessions (a child might not hit the same error type again for
several segments just by chance, same-type errors might legitimately be rare within one
segment). Configurable, but 1 is a placeholder to prove the wiring works end to end,
not a clinically-chosen value.

HESITATION INTERVENTION DISABLED - hesitation errors are still detected and counted in
error_profile, but intervention is intentionally disabled pending real-time streaming
support (SCRUM-108). The duration-tiered approach (3s/6s thresholds) built earlier was
designed for REAL-TIME rescue (catching the child while stuck), but the post-segment
implementation can only deliver help on the NEXT segment after the child has already
finished the attempt. This doesn't achieve the actual goal, so it was deliberately
reverted. Hesitation intervention will remain disabled until SCRUM-108 implements true
real-time streaming detection.
"""
import copy
import logging
import random
from typing import Any, Dict, List, Optional

from eris.error_types import ERROR_TYPE_NORMALIZATION, NON_ERROR_TYPES
from .candidates import generate_candidates
from .engine import on_error_detected, on_recovery_observed, on_recovery_unresolved
from .prioritization import (
    ErrorTypeEvidence,
    rank_error_types,
    validate_max_interventions,
    validate_priority_weights,
)
from .settings import intervention_settings
from .types import (
    OUTCOME_INCONCLUSIVE,
    OUTCOME_PENDING,
    OUTCOME_SESSION_ENDED,
    POLICY_ADAPTIVE,
    UNRESOLVED_OUTCOMES,
    validate_policy,
)

logger = logging.getLogger(__name__)

# See DECISION 1 above - ERROR_TYPE_NORMALIZATION defined in eris/error_types.py
# See NON_ERROR_TYPES comment in eris/error_types.py

# hesitation is a valid error type, but intervention is intentionally paused pending
# SCRUM-108 (real-time streaming support). Detection still happens and counts are
# tracked in error_profile for future use.
DISABLED_ERROR_TYPES = {"hesitation"}

# See "COUNTING IS NOT GATED ON RELIABILITY" above. These error types are always counted
# in error_profile when detected; they only trigger an intervention if they ALSO meet
# min_reliability (the pipeline currently emits them as "candidate", below the default).
COUNT_ONLY_BELOW_THRESHOLD = {"visual_reversal", "whole_word_guessing"}

# See DECISION 2 above.
DEFAULT_MIN_RELIABILITY = "medium"
_RELIABILITY_RANK = {"low": 0, "candidate": 1, "medium": 2, "high": 3}

# InterventionController.snapshot() format; bump when its shape changes (SCRUM-129).
SNAPSHOT_VERSION = 1

# How a triggered intervention ended, in the session trace (RS-4). Still waiting is
# OUTCOME_PENDING; closed without a score is OUTCOME_INCONCLUSIVE or OUTCOME_SESSION_ENDED.
TRACE_RECOVERED = "recovered"  # the error type did not come back: reward 1.0
TRACE_RECURRED = "recurred"    # the error type came back: reward 0.0


def _normalize_error_type(raw_type: str) -> Optional[str]:
    """Normalize error type, returning None for non-error diagnostic categories."""
    if raw_type in NON_ERROR_TYPES:
        return None
    return ERROR_TYPE_NORMALIZATION.get(raw_type, raw_type)


def _meets_reliability(error: Dict[str, Any], min_reliability: str) -> bool:
    threshold = _RELIABILITY_RANK.get(min_reliability, 2)
    return _RELIABILITY_RANK.get(error.get("reliability"), 0) >= threshold


# The two rules above, for readers of a session (the session inspector explains why a
# detection got no intervention with the very rules the controller applied).
def normalized_error_type(raw_type: str) -> Optional[str]:
    """The error type the controller works with, or None if it is not one of the six."""
    return _normalize_error_type(raw_type)


def meets_reliability(error: Dict[str, Any], min_reliability: str) -> bool:
    """Whether a detection is reliable enough to trigger an intervention."""
    return _meets_reliability(error, min_reliability)


class InterventionController:
    """One instance per child per reading session. Pass `self.on_segment_done` as the
    `on_segment_done` callback to eris.service.start_session(), and call `close()` when
    the session ends."""

    def __init__(
        self,
        learner_state,
        learner_matrix,
        epsilon: float = 0.2,
        recovery_window_segments: int = 1,
        min_reliability: str = DEFAULT_MIN_RELIABILITY,
        rng: Optional[random.Random] = None,
        max_interventions_per_segment: Optional[int] = None,
        priority_weights: Optional[Dict[str, float]] = None,
        policy: str = POLICY_ADAPTIVE,
    ):
        # EVAL-1: how an intervention is picked, for the whole session. Everything else is
        # the same under both, except that "fixed" never updates learner_matrix.
        self.policy = validate_policy(policy)
        # Prioritization (SCRUM-69): values not passed explicitly come from
        # assessment_config.json -> "intervention" (validated; bad values raise).
        if max_interventions_per_segment is None or priority_weights is None:
            configured = intervention_settings()
            if max_interventions_per_segment is None:
                max_interventions_per_segment = configured["max_interventions_per_segment"]
            if priority_weights is None:
                priority_weights = configured["priority_weights"]
        self.max_interventions_per_segment = validate_max_interventions(
            max_interventions_per_segment
        )
        self.priority_weights = validate_priority_weights(priority_weights)
        # Per-session tally for the session-evidence part of the score.
        self._segments_seen = 0
        self._type_segment_counts: Dict[str, int] = {}
        self.learner_state = learner_state
        # Optional seeded RNG for the epsilon-greedy draw; None = global `random` module.
        self.rng = rng
        self.learner_matrix = learner_matrix
        self.epsilon = epsilon
        self.recovery_window_segments = recovery_window_segments
        self.min_reliability = min_reliability
        # Each entry: {"error_type", "intervention_id", "segments_waited"}
        self._pending: List[Dict[str, Any]] = []
        # What the last on_segment_done() call actually triggered - the UI layer
        # reads this to know what to display. Each entry also carries `word`/`heard`
        # for context, since "show intervention X" usually needs to know X for what.
        self.last_interventions: List[Dict[str, Any]] = []
        # Interventions closed this session WITHOUT a score, by outcome (see
        # "RECURRENCE" and "SESSION END" in the module docstring).
        self.unresolved_counts: Dict[str, int] = {o: 0 for o in UNRESOLVED_OUTCOMES}
        # The session trace (RS-4): one entry per intervention triggered, in order, with why it
        # was picked and, once known, how it ended. Read-only: nothing here steers a decision.
        self.trace: List[Dict[str, Any]] = []
        self._closed = False

    def _close_unresolved(self, error_type: str, segment_id: str, outcome: str) -> None:
        on_recovery_unresolved(self.learner_state, error_type, segment_id, outcome)
        self.unresolved_counts[outcome] += 1
        self._trace_resolve(error_type, segment_id, outcome)

    def _observe(self, error_type: str, segment_id: str, recurred: bool) -> None:
        """Scores the pending intervention of this type and notes it in the trace."""
        scored: Dict[str, Any] = {}
        on_recovery_observed(
            self.learner_state, self.learner_matrix, error_type, segment_id,
            recurred=recurred, policy=self.policy, outcome=scored,
        )
        if scored:
            self._trace_resolve(
                error_type, segment_id, TRACE_RECURRED if recurred else TRACE_RECOVERED, **scored,
            )

    def _trace_resolve(self, error_type: str, segment_id: str, outcome: str, **scored: Any) -> None:
        """Closes the latest still-waiting trace entry of this type (the same one the engine
        scores or closes: the most recent pending one)."""
        for entry in reversed(self.trace):
            if entry["error_type"] == error_type and entry["outcome"] == OUTCOME_PENDING:
                entry.update(outcome=outcome, resolved_in=segment_id, **scored)
                return

    def close(self) -> Dict[str, int]:
        """End of session: close every still-pending intervention with outcome
        "session_ended" (unscored - its recovery window never closed), log how many, and
        return this session's unresolved_counts. Safe to call more than once."""
        if self._closed:
            return dict(self.unresolved_counts)
        for pending in self._pending:
            self._close_unresolved(pending["error_type"], "session_end", OUTCOME_SESSION_ENDED)
        n_ended = len(self._pending)
        self._pending = []
        self._closed = True
        if n_ended:
            logger.info(
                "Session ended with %d intervention(s) still in their recovery window; "
                "recorded as %r (not scored).", n_ended, OUTCOME_SESSION_ENDED,
            )
        return dict(self.unresolved_counts)

    # --- persistence (SCRUM-129) ---------------------------------------------------------
    # Over HTTP every segment is a separate request, so the controller's per-session state
    # must survive between requests. snapshot() is plain JSON-safe data; restore() rebuilds
    # an equivalent controller. The learner_state and learner_matrix are NOT in the
    # snapshot - they belong to the child, not the session, and are persisted separately.
    # The rng is not persisted either (production uses the global `random` module; tests
    # pass a seeded one to restore()).

    def snapshot(self) -> Dict[str, Any]:
        """JSON-safe copy of this session's settings and runtime state."""
        return copy.deepcopy({
            "version": SNAPSHOT_VERSION,
            "settings": {
                "epsilon": self.epsilon,
                "recovery_window_segments": self.recovery_window_segments,
                "min_reliability": self.min_reliability,
                "max_interventions_per_segment": self.max_interventions_per_segment,
                "priority_weights": self.priority_weights,
                "policy": self.policy,
            },
            "state": {
                "pending": self._pending,
                "last_interventions": self.last_interventions,
                "unresolved_counts": self.unresolved_counts,
                "closed": self._closed,
                "segments_seen": self._segments_seen,
                "type_segment_counts": self._type_segment_counts,
                "trace": self.trace,
            },
        })

    @classmethod
    def restore(
        cls,
        snapshot: Dict[str, Any],
        learner_state,
        learner_matrix,
        rng: Optional[random.Random] = None,
    ) -> "InterventionController":
        """Rebuild a controller from snapshot(). Uses the snapshot's settings, not the
        current assessment_config.json, so a resumed session keeps the settings it started
        with. Raises ValueError on an unknown version or a malformed snapshot."""
        if not isinstance(snapshot, dict) or snapshot.get("version") != SNAPSHOT_VERSION:
            raise ValueError(
                f"unsupported controller snapshot version: "
                f"{snapshot.get('version') if isinstance(snapshot, dict) else snapshot!r}"
            )
        try:
            settings, state = snapshot["settings"], snapshot["state"]
            controller = cls(learner_state, learner_matrix, rng=rng, **settings)
            pending = copy.deepcopy(state["pending"])
            for entry in pending:
                if set(entry) != {"error_type", "intervention_id", "segments_waited"}:
                    raise ValueError(f"malformed pending entry: {entry!r}")
            unresolved = dict(state["unresolved_counts"])
            if set(unresolved) != set(UNRESOLVED_OUTCOMES):
                raise ValueError(f"malformed unresolved_counts: {unresolved!r}")
            controller._pending = pending
            controller.last_interventions = copy.deepcopy(state["last_interventions"])
            controller.unresolved_counts = unresolved
            controller._closed = bool(state["closed"])
            controller._segments_seen = int(state["segments_seen"])
            controller._type_segment_counts = dict(state["type_segment_counts"])
            # Snapshots saved before the trace existed have none.
            trace = copy.deepcopy(state.get("trace", []))
            if not isinstance(trace, list) or not all(isinstance(e, dict) for e in trace):
                raise ValueError(f"malformed trace: {trace!r}")
            controller.trace = trace
        except (KeyError, TypeError) as exc:
            raise ValueError(f"malformed controller snapshot: {exc!r}") from exc
        return controller

    def on_segment_done(self, result: Dict[str, Any], profile: Optional[Dict[str, Any]] = None):
        if self._closed:
            raise RuntimeError(
                "on_segment_done() called after close() - start a new InterventionController "
                "for a new session."
            )
        candidate_errors = result.get("candidate_errors", []) or []
        segment_id = result.get("segment_id", "unknown_segment")

        # Two views of this segment's errors (see "RECURRENCE" in the module docstring):
        #   reliable_types - detections meeting min_reliability (same bar as triggering).
        #   any_types      - every detection, regardless of reliability.
        reliable_types = {
            _normalize_error_type(e["type"]) for e in candidate_errors
            if _meets_reliability(e, self.min_reliability)
        }
        any_types = {_normalize_error_type(e["type"]) for e in candidate_errors}

        # Step 1: resolve anything pending against THIS segment's errors.
        still_pending = []
        for pending in self._pending:
            if pending["error_type"] in reliable_types:
                self._observe(pending["error_type"], segment_id, recurred=True)
                continue  # resolved - drop from pending

            if pending["error_type"] in any_types:
                # Inconclusive: the error type showed up again, but only below
                # min_reliability. Weak evidence of a repeat is neither "recurred" nor
                # "recovered", so close the record as "inconclusive" without scoring it -
                # no on_recovery_observed() call, no Q-value update either way.
                self._close_unresolved(pending["error_type"], segment_id, OUTCOME_INCONCLUSIVE)
                continue

            pending["segments_waited"] += 1
            if pending["segments_waited"] >= self.recovery_window_segments:
                self._observe(pending["error_type"], segment_id, recurred=False)
            else:
                still_pending.append(pending)
        self._pending = still_pending

        # Step 2: this segment's new errors. Each error type is ONE decision per segment
        # (several detections of a type count once). Competing types are ranked
        # (SCRUM-68/69, docs/intervention-prioritization.md) and at most
        # max_interventions_per_segment of them trigger; the rest are only counted.
        reliable: Dict[str, Dict[str, Any]] = {}  # error_type -> evidence this segment
        count_only = set()
        for error in candidate_errors:
            error_type = _normalize_error_type(error["type"])
            if error_type is None:
                continue  # not one of the six error types
            if _meets_reliability(error, self.min_reliability):
                # Same rule as _meets_reliability: a missing/unknown label ranks as "low".
                level = error.get("reliability")
                level = level if level in _RELIABILITY_RANK else "low"
                ev = reliable.setdefault(
                    error_type, {"detections": 0, "best": level, "first_error": error},
                )
                ev["detections"] += 1
                if _RELIABILITY_RANK[level] > _RELIABILITY_RANK[ev["best"]]:
                    ev["best"] = level
            elif error_type in COUNT_ONLY_BELOW_THRESHOLD:
                count_only.add(error_type)  # counted regardless of reliability (item 2)

        # Count-only: below-threshold review-required types, and disabled types.
        for error_type in count_only - set(reliable):
            self._count(error_type)
        for error_type in DISABLED_ERROR_TYPES & set(reliable):
            self._count(error_type)
            del reliable[error_type]

        candidates_by_type = {et: self.actionable_candidates(et) for et in reliable}
        evidence = [
            ErrorTypeEvidence(
                error_type=et, detections=ev["detections"], best_reliability=ev["best"],
                earlier_segment_share=(
                    self._type_segment_counts.get(et, 0) / self._segments_seen
                    if self._segments_seen else 0.0
                ),
            )
            for et, ev in reliable.items()
        ]
        ranked = rank_error_types(
            evidence, candidates_by_type=candidates_by_type,
            skill_profile=self.learner_state["skill_profile"],
            learner_matrix=self.learner_matrix, weights=self.priority_weights,
        )
        selected = ranked[: self.max_interventions_per_segment]

        triggered = []
        for error_type in selected:
            decision: Dict[str, Any] = {}
            intervention_id = on_error_detected(   # counts error_type in error_profile
                self.learner_state, self.learner_matrix,
                error_type, segment_id, epsilon=self.epsilon, rng=self.rng,
                candidates=candidates_by_type[error_type], policy=self.policy,
                decision=decision,
            )
            first = reliable[error_type]["first_error"]
            self._pending.append({
                "error_type": error_type, "intervention_id": intervention_id,
                "segments_waited": 0,
            })
            word = first.get("word") or first.get("heard")
            triggered.append({
                "error_type": error_type,
                "intervention_id": intervention_id,
                "word": word,
                "segment_id": segment_id,
            })
            if intervention_id is not None:
                self.trace.append({
                    "segment_id": segment_id, "error_type": error_type,
                    "intervention_id": intervention_id, "word": word, **decision,
                    "outcome": OUTCOME_PENDING, "resolved_in": None, "reward": None,
                    "q_before": None, "q_after": None,
                })
        # Reliable types that did not get a slot - below the cap, or nothing usable to show
        # - are still counted, exactly as before prioritization existed.
        for error_type in set(reliable) - set(selected):
            self._count(error_type)

        # Session evidence for LATER segments (R3): this segment's reliable types count
        # whether or not they won a slot.
        for error_type in reliable:
            self._type_segment_counts[error_type] = self._type_segment_counts.get(error_type, 0) + 1
        self._segments_seen += 1

        self.last_interventions = triggered
        return triggered

    def actionable_candidates(self, error_type: str) -> List[str]:
        """The interventions usable for this error type RIGHT NOW (SCRUM-68 "Extension
        point"). Its result decides whether the type competes (empty = it does not), feeds
        the expected-benefit tie-break, and is passed to the selector as `candidates` - so
        ranking and selection always agree. SCRUM-71 extends THIS method with cooldown."""
        return generate_candidates(error_type)

    def _count(self, error_type: str) -> None:
        profile = self.learner_state["error_profile"]
        profile[error_type] = profile.get(error_type, 0) + 1
