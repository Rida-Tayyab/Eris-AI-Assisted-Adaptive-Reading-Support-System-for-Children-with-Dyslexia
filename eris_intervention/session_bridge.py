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
(medium/high/candidate all pass, low is filtered out) - configurable via
min_reliability, but the default is a judgment call worth the team's sign-off, not a
spec they handed us.

RECOVERY WINDOW - the MVP definition of "did it recur" is deliberately the simplest
one: did the SAME error_type appear again in the very next segment processed after the
intervention (recovery_window_segments=1 by default)? That is almost certainly too
short for real reading sessions (a child might not hit the same error type again for
several segments just by chance, same-type errors might legitimately be rare within one
segment). Configurable, but 1 is a placeholder to prove the wiring works end to end,
not a clinically-chosen value.
"""
from typing import Any, Dict, List, Optional

from .engine import on_error_detected, on_recovery_observed

# See DECISION 1 above.
ERROR_TYPE_NORMALIZATION: Dict[str, str] = {
    "phonological_omission": "phonological_substitution",
}

# word_substitution and insertion are NOT error types - they are internal diagnostic
# categories that should not trigger interventions. Filter them out before processing.
NON_ERROR_TYPES = {"word_substitution", "insertion"}

# See DECISION 2 above.
DEFAULT_MIN_RELIABILITY = "medium"
_RELIABILITY_RANK = {"low": 0, "candidate": 1, "medium": 2, "high": 3}


def _normalize_error_type(raw_type: str) -> Optional[str]:
    """Normalize error type, returning None for non-error diagnostic categories."""
    if raw_type in NON_ERROR_TYPES:
        return None
    return ERROR_TYPE_NORMALIZATION.get(raw_type, raw_type)


def _meets_reliability(error: Dict[str, Any], min_reliability: str) -> bool:
    threshold = _RELIABILITY_RANK.get(min_reliability, 2)
    return _RELIABILITY_RANK.get(error.get("reliability"), 0) >= threshold


def _compute_hesitation_gap(error: Dict[str, Any], result: Dict[str, Any]) -> Optional[float]:
    """Compute actual pause duration for a hesitation error from word timestamps.
    
    Returns gap in seconds between the word before and word after the hesitation,
    or None if timestamps unavailable.
    
    Word timestamp structure from transcribe_words(): {" word": str, "start": float, "end": float}
    """
    if error.get("type") != "hesitation":
        return None
    
    # Get word_index from the hesitation error
    word_index = error.get("word_index")
    if word_index is None:
        return None
    
    # Get word timestamps from ASR
    asr = result.get("asr")
    if not asr or not asr.get("words"):
        return None
    
    words = asr["words"]
    
    # Find the word at word_index (the word AFTER the hesitation)
    if word_index >= len(words):
        return None
    
    current_word = words[word_index]
    if current_word.get("start") is None:
        return None
    
    # Find the previous word (before the hesitation)
    if word_index == 0:
        # Hesitation before first word - use onset latency
        return current_word["start"]
    
    prev_word = words[word_index - 1]
    if prev_word.get("end") is None:
        return None
    
    # Gap = start of current word - end of previous word
    gap = current_word["start"] - prev_word["end"]
    return max(0.0, gap)  # Ensure non-negative


class InterventionController:
    """One instance per child per reading session. Pass `self.on_segment_done` as the
    `on_segment_done` callback to eris.service.start_session()."""

    def __init__(
        self,
        learner_state,
        learner_matrix,
        epsilon: float = 0.2,
        recovery_window_segments: int = 1,
        min_reliability: str = DEFAULT_MIN_RELIABILITY,
    ):
        self.learner_state = learner_state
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

    def on_segment_done(self, result: Dict[str, Any], profile: Optional[Dict[str, Any]] = None):
        candidate_errors = result.get("candidate_errors", []) or []
        segment_id = result.get("segment_id", "unknown_segment")

        error_types_this_segment = {
            _normalize_error_type(e["type"]) for e in candidate_errors
        }

        # Step 1: resolve anything pending against THIS segment's errors.
        still_pending = []
        for pending in self._pending:
            if pending["error_type"] in error_types_this_segment:
                on_recovery_observed(
                    self.learner_state, self.learner_matrix,
                    pending["error_type"], segment_id, recurred=True,
                )
                continue  # resolved - drop from pending

            pending["segments_waited"] += 1
            if pending["segments_waited"] >= self.recovery_window_segments:
                on_recovery_observed(
                    self.learner_state, self.learner_matrix,
                    pending["error_type"], segment_id, recurred=False,
                )
            else:
                still_pending.append(pending)
        self._pending = still_pending

        # Step 2: handle this segment's new errors - at most one intervention per
        # error_type per segment (if a word is hesitated AND substituted in the same
        # segment, that's still one decision for that error_type, not two).
        triggered = []
        handled_types = set()
        for error in candidate_errors:
            error_type = _normalize_error_type(error["type"])
            if error_type is None:
                continue  # Skip non-error diagnostic categories
            if error_type in handled_types:
                continue
            if not _meets_reliability(error, self.min_reliability):
                continue
            handled_types.add(error_type)


            # Special handling for hesitation: tier by gap duration
            if error_type == "hesitation":
                gap_duration = _compute_hesitation_gap(error, result)
                
                if gap_duration is not None and gap_duration >= 6.0:
                    # Tier 2 (>= 6s): Force pronunciation_playback directly
                    # This is a safety net, not a policy choice - do not log to history
                    intervention_id = "pronunciation_playback"
                    # Skip adding to pending - this is not tracked for Q-learning
                    triggered.append({
                        "error_type": error_type,
                        "intervention_id": intervention_id,
                        "word": error.get("word") or error.get("heard"),
                        "segment_id": segment_id,
                        "note": "forced_safety_net_6s_gap",
                    })
                    continue  # Skip normal processing and pending tracking
                
                elif gap_duration is not None and gap_duration >= 3.0:
                    # Tier 1 (3s-6s): Bandit selection from restricted list (no pronunciation_playback)
                    from .eligibility import eligible_interventions_for
                    from .selector import select_intervention
                    
                    eligible = eligible_interventions_for(error_type)
                    # Remove pronunciation_playback - reserved for tier 2
                    restricted = [i for i in eligible if i != "pronunciation_playback"]
                    
                    if not restricted:
                        continue  # No eligible interventions left
                    
                    # Select from restricted list using bandit
                    # Select from restricted using epsilon-greedy inline
                    import random
                    if random.random() < self.epsilon:
                        intervention_id = random.choice(restricted)
                    else:
                        q_vals = self.learner_matrix.get(error_type, {})
                        intervention_id = max(restricted, key=lambda x: q_vals.get(x, 0.5))
                    # Falls through to normal pending/history tracking below
                else:
                    # Gap < 3s or timestamps unavailable - normal processing
                    intervention_id = on_error_detected(
                        self.learner_state, self.learner_matrix,
                        error_type, segment_id, epsilon=self.epsilon,
                    )
            else:
                # Non-hesitation: normal processing
                intervention_id = on_error_detected(
                    self.learner_state, self.learner_matrix,
                    error_type, segment_id, epsilon=self.epsilon,
                )
            if intervention_id is None:
                continue  # nothing eligible for this error_type - nothing to show

            self._pending.append({
                "error_type": error_type, "intervention_id": intervention_id,
                "segments_waited": 0,
            })
            triggered.append({
                "error_type": error_type,
                "intervention_id": intervention_id,
                "word": error.get("word") or error.get("heard"),
                "segment_id": segment_id,
            })

        self.last_interventions = triggered
        return triggered
