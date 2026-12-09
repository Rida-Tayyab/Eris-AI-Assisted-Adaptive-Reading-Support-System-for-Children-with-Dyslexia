# Assessment rules: one page

**Status: DRAFT for therapist review.** Version 1.3.0 · English only · Every number below is read from
`backend/assessment_config.json`; changing a number there changes the behaviour without any code change.
Results describe reading-support needs only. They are not a clinical assessment.

## How scoring works

- A **scorable** item is one where the child gave a usable answer. If the microphone caught nothing usable (silence, noise, very short
  clip, low speech-recognition confidence) the answer is **unscorable**: it is tried once more, and if it is still unusable it is left out
  of the score. It is never counted as wrong. A skipped item is left out the same way.
- A **check-again zone** sits 5 percentage points either side of each pass mark. A result inside the zone gets a few extra items. After the
  extras the child moves on only if the new result is *above* the zone. If it is still inside the zone, the lower profile is used,
  because giving too much support is safer than too little.
- The order is fixed: Stage 1, then 2, 3, 4, 5. A child stops at the first stage not passed and gets that stage's profile.

## Rules by stage

| Stage | What is measured | Pass mark (check-again zone) | If passed | If not passed |
|---|---|---|---|---|
| **1 Sounds and letters** (12 items: blending 2, saying a word's sounds 2, letter sounds 3, simple words 3, letter names 2; plus a practice item) | Share of scorable items answered correctly | 70% (65% to 75%): 2 extra items | Go to Stage 2 | **Emerging Decoder**, decoding level 0. Error profile marked "low evidence"; no extra word probe. |
| | Fewer than 3 scorable items | | | "Not enough information": repeat the mic check and Stage 1, up to 2 repeats, then stop without a profile. |
| **2 Words and nonwords** (levels 1-4, 3 words each; 4 nonwords) | Words: a level is passed with 2 of 3 correct; levels run upward and stop at the first level not passed. Nonwords: share correct | Reach and pass Level 3, and nonwords at 50% or better (45% to 55%): 2 extra nonwords | Go to Stage 3 | **Developing Decoder**. Decoding level = highest level passed (0-4). |
| **3 Reading a passage** (1 passage at the child's decoding level) | Words read correctly out of all words in the passage | 90% (85% to 95%): 1 extra passage | Go to Stage 4 | **Developing Reader** |
| **4 Fluency** (from the same Stage 3 recording; no new task) | Speed in words correct per minute against the grade benchmark, and the number of long pauses | Speed at 80% of the benchmark or better (75% to 85%: 1 extra passage), and no more than 3 pauses longer than 1 second | Go to Stage 5 | **Growing Fluency** |
| **5 Understanding** (4 questions: literal, order of events, inference, vocabulary or main idea) | Questions answered correctly | 3 of 4 or more. No check-again zone: 4 questions are too few. | **Independent Reader**, good comprehension | **Independent Reader**, needs support |

### Grade benchmark for Stage 4 (words correct per minute)

| Grade | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|
| Benchmark | 29 | 84 | 97 | 120 | 133 | 145 |

A grade outside 1-6 uses the nearest column. Values are the mid-year 50th-percentile figures from the 2017 Hasbrouck and Tindal oral
reading fluency norms as reproduced in [this table](https://www.kirtlandschools.org/Downloads/2017%20Oral%20Reading%20Fluency%20Norms.pdf);
see also [Reading Rockets](https://www.readingrockets.org/article/fluency-norms-chart-2017-update). They are for native English speakers
in the United States and **are provisional here**: the Grade 1 figure was unclear in the sources I could read, and children reading
English as a second language may need lower values.

## Other settings

| Setting | Value | Why |
|---|---|---|
| Retries for an unusable answer | 1 | Draft default |
| Clip shorter than | 0.3 s | Too short to hold an answer |
| Speech-recognition confidence below | 0.5 | Too uncertain to score |
| Slow start (hesitation) | First word starts 2 s or more after the prompt | Placeholder; compare with real recordings |
| Long pause (Stage 4) | 1 s or more between two words | Matches the speech pipeline's current setting |

## Decisions made in this draft

1. **70% pass mark with a 65-75% check-again zone**, as in the plan. A result of exactly 75% is still inside the zone, so only results above 75% pass without extra items.
2. **Fewer than 3 scorable items** repeats Stage 1 up to twice, then ends without a profile.
3. **Failed Stage 1 does not run a word probe.** The error profile is marked "low evidence", as drafted.
4. **Nonwords are skipped if the word ladder stops before Level 3.** The decision is already made, and it keeps the session short for a child who is struggling.
5. **At exactly 50% on nonwords** (2 of 4) the child gets the 2 extra nonwords, because 50% sits inside the check-again zone.
6. **Stage 3 and 4 extras are one more passage**, not extra words. Passage accuracy then covers both passages.
7. **The long-pause limit is a flat 3 per passage.** Passages run from 29 to 82 words, so a flat limit is stricter on long passages. A per-100-words limit may suit better.
8. **Stage 4 uses words correct per minute** for the benchmark. The current speech code divides all passage words by time, which is slightly generous; that is a code change for later.
9. **English only** for now (see below).
10. **Which way an unresolved check-again result falls is a setting** (`borderline.resolve_by`). `lower_level` (draft default, as in the paragraph above) takes the lower profile; `threshold` compares the score with the pass mark. A score of 72% after the extra items fails under the first and passes under the second. Therapist to confirm. See `docs/decision-table.md` for every case.
11. **Nonwords need at least 3 scorable answers.** With fewer, there is not enough information to pass or fail on them.
12. **A passage that cannot be scored is replaced once**, and a session never uses more than 3 passages.
13. **Comprehension is "not assessed"** when the usable answers cannot settle it, even after 2 spare questions. A missing answer never counts against the child.

## Values still provisional (therapist to confirm)

Stage 1: pass mark, margin, minimum scorable items, item counts, number of extra items, number of repeats. Stage 2: the 2-of-3 rule,
Level 3 requirement, nonword pass mark, skipping nonwords after a failed ladder. Stage 3: the 90% mark and the extra-passage rule.
Stage 4: the 80% fraction, the 1-second pause, the limit of 3, and the whole grade table. Stage 5: the 3-of-4 mark. Speech: clip
length, confidence cut-off, slow-start time. The exact list is in the `provisional` field of the config file.

## Questions for the therapist

1. Is 70% the right Stage 1 pass mark for children aged roughly 6-10, and are the 12 items enough?
2. Is 3 long pauses a sensible limit, and is 1 second the right length?
3. Is a second passage a fair way to settle a result between 85% and 95% accuracy?
4. Do the grade speeds suit these children, or should they be lowered?
5. Are 4 comprehension questions, with 3 correct as the mark, enough?

## Open question: English only, or Urdu too?

Assumed **English only**. Adding Urdu changes the speed benchmarks (a separate table), the speech-recognition model, and every word
and passage in the exercise bank. The config has a `language` field so a second set of values can be added later.

## Code not yet reading this file

The Stage 1 backend (separate work, not part of this change) is written to read this config. The older research packages still carry
their own defaults (an 80% sight-word pass in `eris_assessment/types.py`, a 1 s pause and 0.5 confidence in `eris/pipeline.py`).
Wiring them to this file is a separate task.

## Review log

| Date | Reviewer | Feedback | Values changed |
|---|---|---|---|
| | | | |
