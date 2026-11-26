"""eris_intervention/library.py - SCRUM-72: intervention library schema.

One InterventionSpec per intervention id: the metadata later tickets need to filter and
rank interventions (cooldown - SCRUM-70/71; skill-linked prioritization - SCRUM-68/69/63;
learner-context eligibility - SCRUM-73/74).

ELIGIBILITY IS NOT STORED HERE. eligibility.ELIGIBLE_INTERVENTIONS stays the single source
of truth for which interventions are eligible for which error type, and in what ORDER (the
selector's rng.choice over each list depends on that order, and no single ordering of this
library could reproduce every per-error-type list). supported_error_types() derives the
error types for an intervention from it instead of keeping a second copy.

Cooldown LENGTHS are not here either: they are decision thresholds and belong in
assessment_config.json (SCRUM-70/71).

PROVISIONAL VALUES. None of the values below come from the evidence table
("Intervention Evidence Table: Baseline Ranking by Error Type"). Two kinds:
  - STRUCTURAL (modality, delivery, reveals_word): describe what the intervention
    physically is - e.g. pronunciation_playback plays the word, so it reveals it.
  - JUDGMENT CALLS (intrusiveness, target_skills, cooldown_group): pedagogical estimates
    that need the same sign-off path as the evidence-prior values (SCRUM-127) before they
    are presented as validated. Pending review: follow-up ticket for whoever owns
    pedagogical judgment calls.
Open question for that review: moving_word_highlight (evidence-table name, repetition) and
paced_word_highlight (old proposal-placeholder name, omission) are described nowhere in the
project - they may be one pacing highlight under two names. They share cooldown_group
"pacing" either way.
"""
from __future__ import annotations

from dataclasses import dataclass

from .eligibility import ELIGIBLE_INTERVENTIONS
from .types import DEFAULT_SKILLS

MODALITIES = ("audio", "visual_cue", "text_layout", "pacing")
DELIVERIES = (
    "transient",   # a one-off cue attached to a word (plays / highlights, then is gone)
    "persistent",  # changes how the text is presented until switched off
)
INTRUSIVENESS_LEVELS = (
    1,  # light: the child keeps reading, the cue is easy to ignore
    2,  # moderate: noticeably changes the reading flow or the page
    3,  # interrupts reading
)


@dataclass(frozen=True)
class InterventionSpec:
    id: str
    label: str                       # neutral, teacher-facing name (no diagnostic wording)
    modality: str                    # one of MODALITIES
    delivery: str                    # one of DELIVERIES
    target_skills: tuple[str, ...]   # subset of types.DEFAULT_SKILLS; empty = does not
                                     # target one of the four tracked skills
    intrusiveness: int               # one of INTRUSIVENESS_LEVELS
    reveals_word: bool               # True if it gives the child the answer
    cooldown_group: str              # interventions that should share one cooldown

    def __post_init__(self):
        if self.modality not in MODALITIES:
            raise ValueError(f"{self.id}: modality {self.modality!r} not in {MODALITIES}")
        if self.delivery not in DELIVERIES:
            raise ValueError(f"{self.id}: delivery {self.delivery!r} not in {DELIVERIES}")
        if self.intrusiveness not in INTRUSIVENESS_LEVELS:
            raise ValueError(
                f"{self.id}: intrusiveness {self.intrusiveness!r} not in {INTRUSIVENESS_LEVELS}"
            )
        unknown = set(self.target_skills) - set(DEFAULT_SKILLS)
        if unknown:
            raise ValueError(f"{self.id}: unknown target_skills {sorted(unknown)}")
        if not self.cooldown_group:
            raise ValueError(f"{self.id}: cooldown_group must be non-empty")

    @property
    def requires_audio(self) -> bool:
        """Needs sound output on the device (an eligibility condition for SCRUM-73/74)."""
        return self.modality == "audio"


_SPECS = (
    InterventionSpec(
        id="phoneme_audio_cue", label="Play the target sound",
        modality="audio", delivery="transient", target_skills=("letter_sound",),
        intrusiveness=2, reveals_word=False, cooldown_group="audio_model",
    ),
    InterventionSpec(
        id="pronunciation_playback", label="Play the whole word",
        modality="audio", delivery="transient", target_skills=("sight_word",),
        intrusiveness=3, reveals_word=True, cooldown_group="audio_model",
    ),
    InterventionSpec(
        id="syllable_highlight", label="Highlight syllables",
        modality="visual_cue", delivery="transient",
        target_skills=("blending", "nonword_decoding"),
        intrusiveness=1, reveals_word=False, cooldown_group="word_segmentation",
    ),
    InterventionSpec(
        # No tracked skill fits morphological awareness (sight_word is instant whole-word
        # recognition; nonwords have no morphemes), so target_skills is left empty.
        id="morpheme_highlight", label="Highlight word parts",
        modality="visual_cue", delivery="transient", target_skills=(),
        intrusiveness=1, reveals_word=False, cooldown_group="word_segmentation",
    ),
    InterventionSpec(
        id="letter_anchoring", label="Mark easily confused letters",
        modality="visual_cue", delivery="transient", target_skills=("letter_sound",),
        intrusiveness=1, reveals_word=False, cooldown_group="letter_cue",
    ),
    InterventionSpec(
        id="spacing", label="Increase letter and word spacing",
        modality="text_layout", delivery="persistent", target_skills=(),
        intrusiveness=1, reveals_word=False, cooldown_group="text_layout",
    ),
    InterventionSpec(
        id="font_size_increase", label="Increase text size",
        modality="text_layout", delivery="persistent", target_skills=(),
        intrusiveness=1, reveals_word=False, cooldown_group="text_layout",
    ),
    InterventionSpec(
        id="sentence_shortening", label="Show shorter chunks of text",
        modality="text_layout", delivery="persistent", target_skills=(),
        intrusiveness=2, reveals_word=False, cooldown_group="text_chunking",
    ),
    InterventionSpec(
        id="moving_word_highlight", label="Moving highlight along the line",
        modality="pacing", delivery="persistent", target_skills=(),
        intrusiveness=2, reveals_word=False, cooldown_group="pacing",
    ),
    InterventionSpec(
        id="paced_word_highlight", label="Word-by-word paced highlight",
        modality="pacing", delivery="persistent", target_skills=(),
        intrusiveness=2, reveals_word=False, cooldown_group="pacing",
    ),
)

INTERVENTION_LIBRARY: dict[str, InterventionSpec] = {spec.id: spec for spec in _SPECS}
if len(INTERVENTION_LIBRARY) != len(_SPECS):
    raise ValueError("duplicate intervention id in library")


def get_intervention(intervention_id: str) -> InterventionSpec:
    """The library entry for one intervention id. Raises KeyError for an unknown id - an
    intervention without metadata cannot be filtered or ranked, so it is not silently
    treated as having defaults."""
    try:
        return INTERVENTION_LIBRARY[intervention_id]
    except KeyError:
        raise KeyError(f"no library entry for intervention {intervention_id!r}") from None


def supported_error_types(intervention_id: str) -> tuple[str, ...]:
    """Error types this intervention is eligible for, derived from
    eligibility.ELIGIBLE_INTERVENTIONS (in that dict's error-type order)."""
    get_intervention(intervention_id)  # unknown id -> KeyError, same as above
    return tuple(
        error_type for error_type, ids in ELIGIBLE_INTERVENTIONS.items()
        if intervention_id in ids
    )
