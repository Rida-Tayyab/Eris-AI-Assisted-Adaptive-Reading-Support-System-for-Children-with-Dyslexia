# ASM-12 laptop runs: summary

One assessment end to end on the laptop, with the real speech models and the laptop microphone,
driven by `scripts/assessment_live_run.py` (see `backend/README.md`, "End-to-end run on the
laptop"). A team member played the child. Each file pair here (`.md` and `.json`) is one run, written
by the script. Config version 1.11.0, grade 2 test children, 6 December 2026.

`--start-at N` answers the mic check, the practice item and the stages before N right without the
microphone, through the same scoring code (stored with the simulator's pipeline_version, and
marked in the run log). With `--start-at 4` the passage reading is scripted too.

## Result per goal

| Goal | Run (child) | Level reached | How | Verdict |
| --- | --- | --- | --- | --- |
| s1 | 2 | emerging_decoder | all live | as intended |
| s2 | 5 | developing_decoder | all live | as intended (children 3, 4: stopped at Stage 1, see below) |
| s3 | 13 | developing_reader | Stage 1 scripted, Stage 2 and passage live | as intended |
| s4 | 17 | growing_fluency | Stages 1-3 scripted (slow reading) | as intended; the live reading (child 15) was borderline at Stage 3 |
| s5 | 18 | independent_reader, comprehension good | Stages 1-3 scripted, questions live | as intended |

Every finished run: the learner profile was written once, `GET /children/{id}/learner-profile`
returned it, the reading session started from it (`learner_state_source: assessment`, the
profile's `reading_environment`), and no audio file was written.

## Time per stage (live answers)

Each spoken item took 4-5 s from the listen request to stored (wait for speech, 1 s of closing
quiet, the models). Stage 1: 55-75 s; Stage 2 (16 words): about 105 s; a level-4 passage read at a
normal pace: about 80 s including analysis; the 4 questions: about 40 s. A whole assessment is
about 5-6 minutes for a fluent reader.

## Problems found

1. **The microphone opens late (not fixed here, its own task).** The worker opens the input stream
   when the listen request arrives, about 0.5 s after Enter (0.24-0.38 s of it opening the device,
   measured), and keeps only one 0.1 s block before the speech onset. Speech that starts at once
   loses its first sound: pan -> ben/fen, man -> ten, bed -> ved, play -> lay, sit -> it; some words
   were not heard at all, and the first mic checks were "too quiet" although stored peak RMS was
   0.04-0.11 (threshold 0.01). The script now waits `--speak-delay` (0.8 s) and prints SPEAK NOW;
   quiet onsets (p, s) were still cut sometimes. The app shows "listening" at the same moment.
2. **Model timeout too short for a slow passage (fixed).** `reading_speech.worker_timeout_s` was
   30 s; the models take about 0.8 s per second of audio, so a 90 s reading timed out (503), and the
   worker stayed busy (409 microphone_busy) until it finished. Now 120 s (covers a
   `max_passage_s` 120 s passage), a test checks it, and the app's limits are regenerated
   (`LISTEN_TIMEOUT_S` 250).
3. **Short single words and nonwords are the least reliable.** she -> c/g, think -> you,
   carry -> daddy, laugh -> law; all four nonwords "not decoded" in one run, right in a later one.
4. **The borderline band raises the real pass marks.** A careful live reading at 76/82 (92.7%) is in
   the band and stayed at Stage 3. In practice Stage 1 needs 10 of 12, the nonwords 3 of 4, and the
   passage over 95%. Working as configured; a question for the team (the thresholds are provisional).
5. **Word-by-word reading:** 39 long pauses in one reading (limit 3). A 5 s stop ends the passage
   recording.
6. **1B (how many sounds) confused the tester** (ship answered 1). Content question for the team.

Child 14's log also lists an "audio file written": a `.flac` that the test suite wrote in its own
temp folder while that run was open, not app audio. The script now skips `pytest-of-*` folders.

No threshold was changed. The only config change is the model timeout (an operational limit, as
SCRUM-186 changed `end_silence_s`, so no version bump).
