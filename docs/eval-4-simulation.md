# SIMULATION (synthetic learners, no child data): adaptive vs. fixed policy (EVAL-4)

> **This is a simulation. It is not a result from real children, and must not be presented as one.** The learners are made-up probability tables (`eris_intervention/simulation.py`). The outcome follows from the values written into them: it shows how the two policies behave under those assumptions, not whether either one helps a child.

## Setup

- Policies: `adaptive` (epsilon-greedy, epsilon 0.2, learning rate 0.2, starting from the shared evidence priors) and `fixed` (always the top-ranked intervention).
- 200 seeded runs (seeds 0 to 199) per learner, error type and policy; the same learner seeds under both policies.
- Session lengths: 5, 10, 20, 50, 100, 400 trials of one error type.
- Recovery rate: share of trials where the error did not come back.
- Reproduce: `python scripts/simulate_policy_comparison.py --write`

## Summary: simulated recovery rate

Grouped by whether the fixed pick happens to be the synthetic learner's best intervention. Differences are adaptive minus fixed, in percentage points.

| Simulated group | Trials | Cases | Adaptive (sim.) | Fixed (sim.) | Difference |
| --- | --- | --- | --- | --- | --- |
| Fixed pick is the best one | 5 | 3 | 72.3% | 81.7% | -9.4 |
| Fixed pick is the best one | 10 | 3 | 70.8% | 80.9% | -10.0 |
| Fixed pick is the best one | 20 | 3 | 71.6% | 81.3% | -9.7 |
| Fixed pick is the best one | 50 | 3 | 72.2% | 81.4% | -9.2 |
| Fixed pick is the best one | 100 | 3 | 72.6% | 81.3% | -8.7 |
| Fixed pick is the best one | 400 | 3 | 73.5% | 81.6% | -8.2 |
| Fixed pick is not the best one | 5 | 3 | 47.5% | 21.2% | +26.3 |
| Fixed pick is not the best one | 10 | 3 | 56.7% | 21.4% | +35.3 |
| Fixed pick is not the best one | 20 | 3 | 63.5% | 20.3% | +43.2 |
| Fixed pick is not the best one | 50 | 3 | 68.1% | 20.3% | +47.8 |
| Fixed pick is not the best one | 100 | 3 | 69.9% | 20.1% | +49.7 |
| Fixed pick is not the best one | 400 | 3 | 71.7% | 20.1% | +51.6 |

**Only these error types both show a difference and trigger an intervention in live sessions today: `phonological_substitution`.** The table above also averages types the product does not act on. For the live ones, adaptive minus fixed over all session lengths is +29.9 to +57.9 points where the fixed pick is not the best (phonological_substitution, simulated); and -7.8 to -6.2 points where the fixed pick is the best (phonological_substitution, simulated).

## Each case: simulated recovery rate

Mean over runs, with the 5th to 95th percentile of single runs.

| Error type (sim.) | Triggered live? | Synthetic learner | Fixed pick best? | Trials | Adaptive (sim.) | Fixed (sim.) | Difference |
| --- | --- | --- | --- | --- | --- | --- | --- |
| phonological_substitution | yes | strong_responder | no | 5 | 51.1% (20.0% to 80.0%) | 21.2% (0.0% to 60.0%) | +29.9 |
| phonological_substitution | yes | strong_responder | no | 10 | 61.8% (40.0% to 80.0%) | 21.4% (0.0% to 40.0%) | +40.4 |
| phonological_substitution | yes | strong_responder | no | 20 | 69.8% (50.0% to 85.0%) | 20.3% (5.0% to 35.0%) | +49.5 |
| phonological_substitution | yes | strong_responder | no | 50 | 74.8% (64.0% to 84.0%) | 20.3% (12.0% to 28.0%) | +54.5 |
| phonological_substitution | yes | strong_responder | no | 100 | 76.2% (69.0% to 83.0%) | 20.1% (14.0% to 26.0%) | +56.1 |
| phonological_substitution | yes | strong_responder | no | 400 | 78.0% (74.2% to 81.0%) | 20.1% (16.8% to 23.2%) | +57.9 |
| phonological_substitution | yes | weak_responder | yes | 5 | 73.0% (40.0% to 100.0%) | 80.0% (60.0% to 100.0%) | -7.0 |
| phonological_substitution | yes | weak_responder | yes | 10 | 71.5% (40.0% to 100.0%) | 79.3% (60.0% to 100.0%) | -7.8 |
| phonological_substitution | yes | weak_responder | yes | 20 | 72.1% (50.0% to 90.0%) | 79.6% (65.0% to 95.0%) | -7.5 |
| phonological_substitution | yes | weak_responder | yes | 50 | 72.6% (62.0% to 82.0%) | 79.7% (70.0% to 88.0%) | -7.1 |
| phonological_substitution | yes | weak_responder | yes | 100 | 73.0% (66.0% to 80.0%) | 79.7% (73.0% to 86.0%) | -6.7 |
| phonological_substitution | yes | weak_responder | yes | 400 | 73.7% (70.0% to 77.0%) | 79.9% (77.0% to 83.0%) | -6.2 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 5 | 68.7% (20.0% to 100.0%) | 80.0% (60.0% to 100.0%) | -11.3 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 10 | 67.6% (30.0% to 90.0%) | 79.3% (60.0% to 100.0%) | -11.7 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 20 | 68.7% (45.0% to 90.0%) | 79.6% (65.0% to 95.0%) | -10.9 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 50 | 69.7% (56.0% to 80.0%) | 79.7% (70.0% to 88.0%) | -10.0 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 100 | 70.5% (63.0% to 78.0%) | 79.7% (73.0% to 86.0%) | -9.2 |
| whole_word_guessing | no (marked for review, only counted) | strong_responder | yes | 400 | 71.7% (68.2% to 75.2%) | 79.9% (77.0% to 83.0%) | -8.3 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 5 | 47.0% (0.0% to 80.0%) | 21.2% (0.0% to 60.0%) | +25.8 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 10 | 54.4% (20.0% to 80.0%) | 21.4% (0.0% to 40.0%) | +33.0 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 20 | 59.4% (35.0% to 80.0%) | 20.3% (5.0% to 35.0%) | +39.1 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 50 | 63.3% (50.0% to 76.0%) | 20.3% (12.0% to 28.0%) | +43.0 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 100 | 65.3% (56.0% to 75.0%) | 20.1% (14.0% to 26.0%) | +45.1 |
| whole_word_guessing | no (marked for review, only counted) | weak_responder | no | 400 | 66.9% (62.7% to 70.2%) | 20.1% (16.8% to 23.2%) | +46.8 |
| hesitation | no (disabled) | strong_responder | yes | 5 | 75.2% (40.0% to 100.0%) | 85.2% (60.0% to 100.0%) | -10.0 |
| hesitation | no (disabled) | strong_responder | yes | 10 | 73.5% (40.0% to 90.0%) | 84.0% (60.0% to 100.0%) | -10.5 |
| hesitation | no (disabled) | strong_responder | yes | 20 | 74.0% (55.0% to 90.0%) | 84.7% (70.0% to 95.0%) | -10.6 |
| hesitation | no (disabled) | strong_responder | yes | 50 | 74.3% (62.0% to 84.0%) | 84.7% (76.0% to 92.0%) | -10.5 |
| hesitation | no (disabled) | strong_responder | yes | 100 | 74.3% (66.0% to 81.0%) | 84.6% (78.0% to 91.0%) | -10.3 |
| hesitation | no (disabled) | strong_responder | yes | 400 | 75.0% (71.2% to 78.0%) | 85.0% (82.0% to 87.5%) | -10.0 |
| hesitation | no (disabled) | weak_responder | no | 5 | 44.4% (20.0% to 60.0%) | 21.2% (0.0% to 60.0%) | +23.2 |
| hesitation | no (disabled) | weak_responder | no | 10 | 53.9% (30.0% to 80.0%) | 21.4% (0.0% to 40.0%) | +32.5 |
| hesitation | no (disabled) | weak_responder | no | 20 | 61.4% (40.0% to 75.0%) | 20.3% (5.0% to 35.0%) | +41.1 |
| hesitation | no (disabled) | weak_responder | no | 50 | 66.2% (54.0% to 76.0%) | 20.3% (12.0% to 28.0%) | +45.9 |
| hesitation | no (disabled) | weak_responder | no | 100 | 68.1% (58.0% to 76.0%) | 20.1% (14.0% to 26.0%) | +47.9 |
| hesitation | no (disabled) | weak_responder | no | 400 | 70.1% (65.8% to 73.8%) | 20.1% (16.8% to 23.2%) | +50.1 |

## Each case: simulated convergence to the learner's hidden best intervention

"Late picks": share of the last quarter of trials that used the best intervention. "Settled": share of runs whose pick with no exploration is the best one. The fixed policy cannot converge: it is 100% or 0% from the first trial. Because adaptive keeps exploring, its late picks cannot be expected to reach 100%: the most it can average is 90% with two interventions, 87% with three and 85% with four.

| Error type (sim.) | Synthetic learner | Hidden best | Fixed pick | Trials | Adaptive late picks (sim.) | Adaptive settled (sim.) | Fixed late picks (sim.) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 5 | 75.5% | 87.5% | 0.0% |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 10 | 86.5% | 98.5% | 0.0% |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 20 | 89.7% | 99.0% | 0.0% |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 50 | 90.5% | 100.0% | 0.0% |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 100 | 89.9% | 100.0% | 0.0% |
| phonological_substitution | strong_responder | phoneme_audio_cue | syllable_highlight | 400 | 89.8% | 100.0% | 0.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 5 | 89.5% | 94.0% | 100.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 10 | 87.2% | 96.5% | 100.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 20 | 88.6% | 97.5% | 100.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 50 | 89.6% | 98.5% | 100.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 100 | 89.9% | 99.5% | 100.0% |
| phonological_substitution | weak_responder | syllable_highlight | syllable_highlight | 400 | 90.0% | 100.0% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 5 | 82.5% | 88.5% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 10 | 81.8% | 89.5% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 20 | 83.5% | 95.0% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 50 | 85.7% | 99.5% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 100 | 85.8% | 99.5% | 100.0% |
| whole_word_guessing | strong_responder | morpheme_highlight | morpheme_highlight | 400 | 86.4% | 99.5% | 100.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 5 | 63.0% | 73.5% | 0.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 10 | 75.2% | 87.0% | 0.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 20 | 82.3% | 92.5% | 0.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 50 | 84.1% | 97.5% | 0.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 100 | 85.1% | 96.5% | 0.0% |
| whole_word_guessing | weak_responder | spacing | morpheme_highlight | 400 | 85.3% | 97.5% | 0.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 5 | 83.5% | 95.0% | 100.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 10 | 85.2% | 95.0% | 100.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 20 | 83.9% | 97.5% | 100.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 50 | 85.3% | 97.0% | 100.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 100 | 85.0% | 99.5% | 100.0% |
| hesitation | strong_responder | pronunciation_playback | pronunciation_playback | 400 | 84.8% | 100.0% | 100.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 5 | 72.0% | 86.0% | 0.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 10 | 79.2% | 95.0% | 0.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 20 | 81.7% | 95.0% | 0.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 50 | 83.9% | 99.5% | 0.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 100 | 83.6% | 98.5% | 0.0% |
| hesitation | weak_responder | syllable_highlight | pronunciation_playback | 400 | 84.5% | 98.0% | 0.0% |

## What this does not cover

- No signal for `visual_reversal`, `repetition`, `omission`: both synthetic learners respond equally to every intervention, so these are left out.
- The scenario names describe the original evidence ranking. The team has since ranked `syllable_highlight` first for `phonological_substitution`, so for that error type the fixed pick suits `weak_responder` and not `strong_responder`.
- The gaps written into the synthetic learners are very large (the best intervention works 75% to 85% of the time, the others 15% to 30%). That makes the best one easy to find. Smaller differences would be harder to find and worth less, so do not read the trial counts or the size of adaptive's gain as expectations for children.
- Each synthetic learner's response never changes, trials are independent, and one error type is run at a time. There is no fatigue, practice effect, unclear detection or session boundary.
- Recovery here is one immediate draw per trial. In the product it is judged over a recovery window of later segments, so these numbers are not comparable with real ones.
- Reading speed and accuracy are not simulated.

## Real-data result (EVAL-3)

**Not available yet.** EVAL-3's per-arm results from stored sessions are to be reported beside this simulation when they exist. This simulation does not replace them.
