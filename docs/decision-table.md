# Stage state machine: decision table (D2-2)

`backend/app/assessment/state_machine.py`. Every number below is the value in `assessment_config.json` v1.3.0 and can be changed
there. The scenarios are the ones in `backend/tests/test_state_machine.py` and can be reused for the Day 5 simulation tests.
Results describe reading-support needs only; they are not a clinical assessment.

## What the machine returns

| Action | Meaning |
|---|---|
| `ServeItems(task_code, count, level?)` | Next planned items. `level` is set for passages (`S3`) and questions (`S5`). |
| `ServeExtraItems(stage, task_code, count, level?, reason)` | Reserve items. `reason` is `borderline` (score inside the check-again zone) or `replacement` (a word, nonword, passage or question that could not be scored). |
| `RepeatMicCheck` | Stage 1 has fewer than 3 scorable items. The caller adds 1 to `stage1_repeats` and records the repeat under a new, higher `stage_run_id`, keeping earlier results. Each item counts once (`counted_results`). |
| `StageComplete(stage, outcome, score, borderline, extra_items_used, detail)` | The caller stores it in `state.stage_results`, then calls again. `score` and `extra_items_used` are the blueprint's `stage_outcomes.sN.score` and `.extra_items_used`. |
| `Finish(decision)` | Final decision, with the learner-profile fields from the Assessment Output Blueprint (section 3, group B). Nothing later is served. |

## Check-again zone (all stages with a pass mark)

| Score vs pass mark | Extra items left | Result |
|---|---|---|
| Above mark + margin, or below mark - margin | any | Compared with the mark directly. No extras. |
| Within the margin (edges included) | yes | `ServeExtraItems` for the remaining extras. Score is recomputed over all scorable items. |
| Within the margin | none | `borderline.resolve_by = lower_level`: not passed, `borderline` true. `threshold`: passed if score >= mark, `borderline` true. |
| Any, margin set to 0 | | No zone: plain comparison with the mark. |

Extras are counted from the results already stored, whatever their status, so a stage never gets more than its configured number.
Stage 1: 2 items from task `1D`. Stage 2 nonwords: 2, capped by the reserve. Stage 3 and Stage 4: 1 more passage each (separate allowances), while the session is under 3 passages.
Stage 5 has no zone. `borderline_decision` is true when any stage was settled inside the zone after its extras (under `threshold` the score may still pass).

## Per stage

| Stage | Score | Pass | Not passed |
|---|---|---|---|
| 1 | correct / scorable over the 12 core items (+ extras) | 70% (zone 65-75%) | `emerging_decoder`, decoding level 0, failed stage 1. Fewer than 3 scorable: `RepeatMicCheck`, up to 2 repeats, then `insufficient_data` with no profile. |
| 2 words | per level: correct of 3 | level passed at 2 correct; failed when 2 are wrong; otherwise a spare word replaces the unscorable one; still open: `insufficient_data` | Ladder stops at the first failed level. Failing level 1, 2 or 3 means Stage 2 fails and nonwords are skipped (`nonwords_after_failed_ladder` false). The Stage 2 `score` is the ladder share (words correct / attempted, blueprint 4.1); the nonword score is in `detail`. |
| 2 nonwords (gate only) | correct / scorable of 4 (+ extras); fewer than 3 scorable after spares is `insufficient_data` (a fail if the ladder already failed) | Level 3 passed and nonwords >= 50% (zone 45-55%) | `developing_decoder`, failed stage 2. Decoding level = highest level passed (0-4); failing level 4 after passing 3 keeps 3 and Stage 2 can still pass. |
| 3 | words correct / words read, over the Stage 3 passages. An unusable passage is replaced once; still nothing usable: `insufficient_data` | 90% (zone 85-95%) | `developing_reader`, failed stage 3 |
| 4 | WPM / grade benchmark; long pauses. An unusable extra passage is replaced once | WPM >= 80% of benchmark (zone 75-85%) and long pauses <= 3 (average per passage). Stage score = min(ratio, 1); the raw ratio is in `detail`. | `growing_fluency`, failed stage 4 |
| 5 | correct of 4 | 3 or more: `good` | `needs_support` once 2 are wrong. Level stays `independent_reader`. Unscorable or skipped questions are never counted as wrong: they are replaced from 2 spare questions. If the status is still open after that, the stage is `insufficient_data` and comprehension is `not_assessed` (the assessment is still `completed`). Blueprint section 6 needs amending to allow this. |

Unscorable and skipped responses are left out everywhere. If that leaves Stage 1, 2 or 3 without enough evidence the result is
`insufficient_data`, never a fail. For `insufficient_data` the decision has `reading_profile` null; the caller must not overwrite the learner profile (blueprint section 6).

A session never has more than 3 passages (the content bank holds 3 per level). When none are left, a score in the zone is settled by `borderline.resolve_by` without an extra passage.

Decision fields for levels below Independent Reader: `comprehension_status` is `not_assessed`; `decoding_level` is 0 when no level was passed (read it with `stage_reached`); `passage_level` is `max(decoding_level, 1)`.

## Scenarios

Grade 3 (benchmark 97 WPM). `c` correct, `w` wrong.

| Scenario | Script | Reading profile | Comprehension | Decoding / passage level | Stage reached | Failed stage |
|---|---|---|---|---|---|---|
| Emerging Decoder | S1 6 of 12 | `emerging_decoder` | `not_assessed` | 0 / 1 | 1 | 1 |
| Developing Decoder (ladder) | S1 11 of 12; 2A `ccc`, 2B `cwc`, 2C `wwc` | `developing_decoder` | `not_assessed` | 2 / 2 | 2 | 2 |
| Developing Decoder (nonwords) | S1 12; L1-L4 `ccc`; 2E `cwww` | `developing_decoder` | `not_assessed` | 4 / 4 | 2 | 2 |
| Developing Reader | as above, nonwords `cccc`; passage 80% | `developing_reader` | `not_assessed` | 4 / 4 | 3 | 3 |
| Growing Fluency | passage 98%, 40 WPM | `growing_fluency` | `not_assessed` | 4 / 4 | 4 | 4 |
| Independent, good | passage 98%, 100 WPM; S5 `cccc` | `independent_reader` | `good` | 4 / 4 | 5 | none |
| Independent, needs support | S5 `ccww` | `independent_reader` | `needs_support` | 4 / 4 | 5 | none |
| G: borderline then pass | S1 9 of 12, extras `cc` (11 of 14), then as Independent good | `independent_reader` | `good` | 4 / 4 | 5 | none |
| Not enough information | S1 all unscorable, 3 attempts | none | `not_assessed` | 0 / 1 | 1 | none |

### Boundary cases

| Case | Result |
|---|---|
| Stage 1, margin 0, 7 of 10 / 6 of 10 / 8 of 10 | pass / fail / pass |
| Stage 1, 20 items, 12, 13, 15, 16 correct | fail, extras, extras, pass |
| Stage 1, 9 of 12 then extras `cc` / `ww` / `cw` | pass / fail / still in zone (71%): `lower_level` fail, `threshold` pass |
| Stage 2, nonwords 49 of 100 / 50 of 100, margin 0 | fail / pass |
| Stage 2, nonwords `ccww`, `cwww`, `cccw` (default config) | extras, fail, pass |
| Stage 3, 89.9% and 90.0%, extra passage the same | in zone: `lower_level` fail both; `threshold` fail / pass |
| Stage 4, 79% and 80% of benchmark, extra passage the same | in zone: `lower_level` fail both; `threshold` fail / pass |
| Stage 4, 4 long pauses at a clear speed | `growing_fluency` |
| Stage 5, `cccc`, `cccw`, `ccww`, `cwww`, `cccs`, `cwwu` | good, good, needs support, needs support, good, needs support |
| Stage 5, `ccuu` then spares `cu` / `ww` / `uu` | good / needs support / not assessed |
| Stage 5, all skipped or unusable | not assessed |
| Stage 2, 1 or 2 / 3 scorable nonwords, all correct | `insufficient_data` / pass |
| Stage 3, planned passage unusable, replacement 98% / unusable | pass / `insufficient_data` |
| Stage 3, 90%, extra passage unusable, replacement 100% words correct | pass |
