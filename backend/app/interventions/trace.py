"""The session trace (RS-4): what the adaptive loop did in one reading session, read back from
what was stored, for a researcher watching a demo.

Read-only. Nothing here changes a session, and nothing here is sent to the child's app. Three
stored things are joined:
- reading_segments: what was detected in each segment (word-level results, never audio);
- reading_sessions.controller_state_json["state"]["trace"]: one entry per intervention the
  loop triggered, with why it was picked (explore or exploit, the estimate of every option) and
  how it ended (see eris_intervention.session_bridge, "trace");
- reading_sessions.controller_state_json["settings"]: the rules this session ran on.

A detected error that got no intervention is listed too, with the rule that kept it back, so
the reader can see the loop leave something alone on purpose.
"""
from typing import Any

from eris.error_types import NON_ERROR_TYPES
from eris_intervention.library import get_intervention
from eris_intervention.session_bridge import (
    DISABLED_ERROR_TYPES,
    meets_reliability,
    normalized_error_type,
)
from eris_intervention.types import OUTCOME_INCONCLUSIVE, OUTCOME_PENDING, OUTCOME_SESSION_ENDED
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ReadingSegment, ReadingSession

# Plain words for the six reading patterns (no diagnostic wording: these describe what was
# heard in one segment, not the child).
ERROR_LABELS = {
    "phonological_substitution": "Swapped a sound",
    "visual_reversal": "Mixed up look-alike letters",
    "whole_word_guessing": "Guessed the whole word",
    "hesitation": "Paused for a long time",
    "repetition": "Repeated a word",
    "omission": "Skipped a word",
}

# The outcome of an intervention in a session that ran before the trace was kept.
OUTCOME_NOT_RECORDED = "not_recorded"

# Why a detection got no intervention.
NOT_ACTED_PAUSED = "paused"            # help for this pattern is switched off for now
NOT_ACTED_UNSURE = "not_reliable"      # the detection was below the reliability bar
NOT_ACTED_NO_SLOT = "no_slot"          # another pattern took the segment's slot, or nothing fit


def error_label(error_type: str) -> str:
    return ERROR_LABELS.get(error_type, error_type.replace("_", " ").capitalize())


def intervention_label(intervention_id: str) -> str:
    try:
        return get_intervention(intervention_id).label
    except KeyError:  # the library changed since this session ran
        return intervention_id


def _noticed(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "error_type": normalized_error_type(e["type"]),
            "reported_as": e["type"],
            "word": e.get("word"),
            "expected": e.get("expected"),
            "heard": e.get("heard"),
            "reliability": e.get("reliability"),
        }
        for e in errors
        if e["type"] not in NON_ERROR_TYPES and normalized_error_type(e["type"]) is not None
    ]


def _not_acted(
    errors: list[dict[str, Any]], acted_on: set[str], min_reliability: str
) -> list[dict[str, str]]:
    """Each detected type that got no intervention, and the rule that kept it back."""
    left: dict[str, str] = {}
    for error in errors:
        error_type = normalized_error_type(error["type"])
        if error_type is None or error_type in acted_on or error_type in left:
            continue
        reliable = [
            e for e in errors
            if normalized_error_type(e["type"]) == error_type
            and meets_reliability(e, min_reliability)
        ]
        if not reliable:
            left[error_type] = NOT_ACTED_UNSURE
        elif error_type in DISABLED_ERROR_TYPES:
            left[error_type] = NOT_ACTED_PAUSED
        else:
            left[error_type] = NOT_ACTED_NO_SLOT
    return [{"error_type": t, "label": error_label(t), "reason": r} for t, r in left.items()]


def _action(entry: dict[str, Any], positions: dict[str, int]) -> dict[str, Any]:
    estimates = entry.get("estimates") or {}
    options = [
        {"intervention_id": i, "label": intervention_label(i), "estimate": q}
        for i, q in sorted(estimates.items(), key=lambda item: -item[1])
    ]
    best = options[0] if options else None
    return {
        "error_type": entry["error_type"],
        "error_label": error_label(entry["error_type"]),
        "word": entry.get("word"),
        "intervention_id": entry["intervention_id"],
        "intervention_label": intervention_label(entry["intervention_id"]),
        "mode": entry.get("mode"),
        "estimate": entry.get("estimate"),
        "options": options,
        "best_known": best,
        "outcome": entry["outcome"],
        "reward": entry.get("reward"),
        "q_before": entry.get("q_before"),
        "q_after": entry.get("q_after"),
        # The segment (by position) whose result settled it; None when the session ended first.
        "settled_in_position": positions.get(entry.get("resolved_in")),
    }


def _summary(segments: list[dict[str, Any]]) -> dict[str, int]:
    actions = [a for s in segments for a in s["actions"]]

    def count(outcome: str) -> int:
        return sum(1 for a in actions if a["outcome"] == outcome)

    return {
        "segments": len(segments),
        "errors_noticed": sum(len(s["noticed"]) for s in segments),
        "interventions": len(actions),
        "best_known": sum(1 for a in actions if a["mode"] == "exploit"),
        "tried_something_new": sum(1 for a in actions if a["mode"] == "explore"),
        "fixed_baseline": sum(1 for a in actions if a["mode"] == "fixed"),
        "recovered": count("recovered"),
        "recurred": count("recurred"),
        "unclear": count(OUTCOME_INCONCLUSIVE),
        "ended_before_known": count(OUTCOME_SESSION_ENDED),
        "waiting": count(OUTCOME_PENDING),
    }


def build_trace(db: Session, reading_session_id: int) -> dict[str, Any] | None:
    """The trace of one reading session, or None if there is no such session."""
    row = db.get(ReadingSession, reading_session_id)
    if row is None:
        return None
    controller = row.controller_state_json
    settings = controller["settings"]
    entries = controller["state"].get("trace", [])
    stored = db.scalars(
        select(ReadingSegment)
        .where(ReadingSegment.reading_session_id == reading_session_id)
        .order_by(ReadingSegment.position)
    ).all()
    positions = {s.segment_id: s.position for s in stored}

    segments = []
    for segment in stored:
        mine = [e for e in entries if e["segment_id"] == segment.segment_id]
        if not entries:  # a session from before the trace: only what was chosen is known
            mine = [{**t, "outcome": OUTCOME_NOT_RECORDED} for t in segment.interventions_json]
        errors = segment.candidate_errors_json
        segments.append({
            "position": segment.position,
            "segment_id": segment.segment_id,
            "noticed": _noticed(errors),
            "actions": [_action(e, positions) for e in mine],
            "not_acted": _not_acted(
                errors, {e["error_type"] for e in mine}, settings["min_reliability"]
            ),
        })
    return {
        "session": {
            "id": row.id,
            "child_id": row.child_id,
            "status": row.status.value,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "ended_at": row.ended_at.isoformat() if row.ended_at else None,
            "passage_id": row.passage_id,
            "config_version": row.config_version,
        },
        "settings": {
            # Sessions from before EVAL-1 stored no policy: they were all adaptive.
            "policy": settings.get("policy", "adaptive"),
            "explore_share": settings["epsilon"],
            "recovery_window_segments": settings["recovery_window_segments"],
            "min_reliability": settings["min_reliability"],
            "max_interventions_per_segment": settings["max_interventions_per_segment"],
        },
        "summary": _summary(segments),
        "segments": segments,
        # A session that ran before the loop kept a trace shows what was detected and chosen
        # (from the stored segments) but not why, so the page says so instead of looking empty.
        "recorded_before_trace": not entries and any(s.interventions_json for s in stored),
    }


def list_sessions(db: Session, limit: int = 50) -> list[dict[str, Any]]:
    """The newest reading sessions, for finding the one to open."""
    rows = db.scalars(
        select(ReadingSession).order_by(ReadingSession.id.desc()).limit(limit)
    ).all()
    counts = {
        row.id: row.controller_state_json["state"].get("segments_seen", 0) for row in rows
    }
    return [
        {
            "id": row.id,
            "child_id": row.child_id,
            "status": row.status.value,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "policy": row.controller_state_json["settings"].get("policy", "adaptive"),
            "segments": counts[row.id],
            "interventions": len(row.controller_state_json["state"].get("trace", [])),
        }
        for row in rows
    ]
