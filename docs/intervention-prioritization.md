# Intervention prioritization (SCRUM-68)

When one reading segment contains several error types, these rules decide which one gets
an intervention. They are implemented in SCRUM-69 (`eris_intervention/session_bridge.py`).

**Status: design approved; values provisional.** The cap, weights and error-type-to-skill
mapping below are starting points, not validated numbers. The mapping is pending
pedagogical sign-off under SCRUM-128, together with the intervention library values.

## Why this is needed

Before this change, every error type in a segment triggered its own intervention, in
whatever order the detection pipeline listed them. One segment with a repetition, an
omission and two phonological substitutions triggered three interventions at once. A
ranking on its own would change nothing; it only matters together with a cap (R1).

## R1. Cap per segment

At most `max_interventions_per_segment` interventions are triggered per segment.
Default **1**, so the child gets one support at a time.

Error types that compete but fall below the cap are still **counted** in the error profile,
exactly as now. They do not trigger an intervention and do not create a pending record.

## R2. Which error types compete

An error type in the segment competes only if all of these hold:

- it is one of the six error types (not `word_substitution` or `insertion`);
- at least one detection of it meets `min_reliability`;
- it is not disabled (currently `hesitation`, pending SCRUM-108);
- it has at least one usable intervention right now (see "Extension point" below).

Detections that are only counted (visual reversal and whole-word guessing at `candidate`
reliability, below the default threshold) are counted as before and do not compete.

## R3. Priority score

Each competing error type gets a score between 0 and 1:

```
score = (w_skill * skill_weakness + w_session * session_evidence
         + w_reliability * reliability + w_severity * severity)
        / (w_skill + w_session + w_reliability + w_severity)
```

| Part | Definition | Weight (start) |
|---|---|---|
| `skill_weakness` | `1 - mean(skill_profile[s])` over the skills mapped to the error type in R4; `0.5` if none are mapped | 0.4 |
| `session_evidence` | `0.5 * (share of earlier segments this session in which the type was detected at or above min_reliability) + 0.5 * min(detections in this segment, 3) / 3`; the first half is 0 on the first segment | 0.4 |
| `reliability` | best reliability among this segment's qualifying detections: high 1.0, medium 0.5, candidate 0.25, low 0.0 | 0.2 |
| `severity` | error severity from SCRUM-64, in [0, 1] | **0** |

Rules for the weights:

- All weights are 0 or more and at least one is above 0.
- Severity stays at weight 0 until SCRUM-64 exists. If its weight is set above 0 while no
  severity value is available, that is an error, not a silent 0.
- A segment's detections count toward that session's "earlier segments" share whether or
  not that error type won the cap.

## R4. Error type to skills (provisional, SCRUM-128)

| Error type | Skills it reflects | Reason |
|---|---|---|
| phonological_substitution | letter_sound, blending | wrong sound for a letter or in blending |
| visual_reversal | letter_sound | letter identity confusion |
| whole_word_guessing | nonword_decoding | guessing in place of decoding |
| omission | none | word skipping or tracking; no tracked skill fits |
| repetition | none | a fluency behaviour; fluency is not tracked |
| hesitation | sight_word | slow word recognition (automaticity) |

"None" means `skill_weakness` is the neutral 0.5 for that error type.

## R5. Ties

Scores are compared rounded to 6 decimal places. Ties are broken by:

1. **Expected benefit**: the highest current effectiveness estimate among the error type's
   usable interventions, using the same fallback for missing cells as the selector. This
   prefers the error type the system is most likely to help with, and matters most at the
   start, when every skill is 0.5 and every detection is medium, so all scores tie.
2. **Fixed order**: `DEFAULT_ERROR_TYPES` order, so the result is always deterministic.

## Extension point for cooldown (SCRUM-71)

One function answers "which interventions can be used for this error type right now":
`actionable_candidates(error_type, ...)`. In SCRUM-69 it returns the eligible interventions
(`generate_candidates`). SCRUM-71 extends this one function to also remove interventions on
cooldown. Its result is used for all three of:

- R2: an empty list means the error type does not compete;
- R5: expected benefit is computed over it;
- selection: it is passed to `on_error_detected` as the `candidates` argument.

So the ranking and the selector always agree on what is usable.

## Configuration

Added to `backend/assessment_config.json` in SCRUM-69, in a new `intervention` section,
listed under `provisional`:

```json
"intervention": {
  "max_interventions_per_segment": 1,
  "priority_weights": {
    "skill_weakness": 0.4, "session_evidence": 0.4, "reliability": 0.2, "severity": 0.0
  }
}
```

## Testable properties

SCRUM-69's tests check these:

1. **Order-independent**: the result does not depend on the order of `candidate_errors`.
2. **Monotonic**: making one part of an error type's score worse never raises its rank.
3. **Capped**: never more than `max_interventions_per_segment` interventions per segment;
   competing types below the cap are counted, not triggered.
4. **Deterministic**: the same inputs give the same ranking.
5. **Separable**: with every weight but one set to 0, ranking follows that one part alone.
6. **Eligibility**: an error type with no usable intervention never takes a slot from one
   that has one.

## Not decided here

- Cooldown lengths and what counts as a "reading unit" (SCRUM-70/71).
- How severity is computed (SCRUM-64).
