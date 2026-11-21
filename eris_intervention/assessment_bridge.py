"""eris_intervention/assessment_bridge.py - SCRUM-107: turn one assessment session's
output into a fresh LearnerState for this module.

Source contract: "ERIS - Assessment Output Blueprint" (Fatima, draft v0.1, 21 Nov 2026).
That doc defines learner_profiles + skill_profile_snapshots in full. It does NOT yet
define error_profile_snapshots - its own section 7 explicitly flags this as needing its
own blueprint later. So this bridge can only partially seed a child's starting state
right now:
  - skill_profile: seeded directly from real scores (full fidelity).
  - error_profile: left at the neutral all-zero default from new_learner_state() -
    NOT fabricated from top_error_types, because top_error_types is an ORDERED LIST of
    up to 3 names (the most frequent error types), not real per-type counts. Treating
    list position as a count would be inventing data the blueprint doesn't actually
    provide. Use extract_top_error_hint() below if you want that ordering as a
    tie-breaking hint for the selector - but it is explicitly NOT the same thing as
    error_profile counts, and is never written into the LearnerState itself.

SCOPE WARNING - read before wiring this in: this bridge runs ONCE, right after an
assessment session completes, to set a child's STARTING point. It is NOT the mechanism
for calling on_error_detected() during normal day-to-day reading sessions - that needs
its own live-event contract (the blueprint mentions a `reading_events` raw-evidence
table in its section 2 architecture diagram, but that table's per-event shape has not
been blueprinted yet). Do not call this bridge from inside the per-word error loop.
"""
from typing import Any, Dict, List, Optional

from .types import LearnerState, new_learner_state

# Assessment skill key -> eris_intervention skill key. Only the 4 skills this module
# tracks (proposal Section 5.1.2) have a mapping. The assessment blueprint measures
# more skills than that (segmenting, letter_id, connected_text, fluency, comprehension)
# - those are real, valid measurements, just not ones this module currently
# personalizes intervention selection on. Extending DEFAULT_SKILLS to track them is a
# separate, later decision - not assumed here.
SKILL_NAME_MAP: Dict[str, str] = {
    "blending": "blending",
    "letter_sound": "letter_sound",
    "sight_word": "sight_word",
    "nonword": "nonword_decoding",
}


def seed_learner_state_from_assessment(
    skill_profile_snapshot: Dict[str, Any],
) -> LearnerState:
    """Builds a fresh LearnerState from one completed assessment's skill_profile_snapshot
    (blueprint section 4 - specifically its `skills` object).

    A skill with score=null means "not reached" per the blueprint's own convention
    (section 1: "null means not assessed... 0 or 0.0 means assessed, none correct").
    Those two cases must not be treated the same: null keeps the neutral 0.5 default
    from new_learner_state() (we genuinely don't know), while an actual 0.0 score is
    carried over as-is (we know, and it's low).
    """
    state = new_learner_state()
    skills = skill_profile_snapshot.get("skills", {}) or {}

    for assessment_key, our_key in SKILL_NAME_MAP.items():
        entry = skills.get(assessment_key)
        if entry is not None and entry.get("score") is not None:
            state["skill_profile"][our_key] = round(float(entry["score"]), 3)
        # else: null/missing -> leave the neutral 0.5 default in place.

    return state


def extract_top_error_hint(learner_profile: Dict[str, Any]) -> List[str]:
    """Returns learner_profile['top_error_types'] verbatim - an ORDERED list of up to 3
    error type names, most frequent first, per the blueprint (section 3, group D).

    This is a priority HINT only - e.g. "ask the selector to weight these error types'
    exploration slightly earlier" - never real counts. It is deliberately kept separate
    from LearnerState (not merged into error_profile) so nothing downstream can mistake
    list position for a tally. Returns [] if the key is missing, or if
    error_evidence_level was effectively low (the blueprint says top_error_types "may be
    empty when evidence is low" - callers should treat an empty list as "no hint
    available", not as "zero errors ever happened").
    """
    return list(learner_profile.get("top_error_types") or [])
