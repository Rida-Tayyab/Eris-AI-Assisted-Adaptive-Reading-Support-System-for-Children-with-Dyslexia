# Study arms: adaptive vs. fixed (EVAL-2)

Each child is in one arm of the comparison, and every reading session of theirs runs under it.

| Arm | What the reading sessions do |
| --- | --- |
| `adaptive` | Picks help from the child's own estimates, sometimes tries another, and learns from results. |
| `fixed` | Always gives the help ranked first in the evidence table. No exploring, no learning. |

## How a child is assigned

- At their **first reading session**, once. The assessment is the same for both arms.
- **At random**, each child on their own, with the share given to `fixed` set in
  `backend/assessment_config.json` (`study.fixed_arm_share`, now 0.5).
- The app does not send an arm and is not told it.

Because each child is drawn independently, a small group can come out uneven (with 10 children,
a split of 8 to 2 or worse happens about 1 time in 9). If the study needs equal groups, decide
that **before** enrolling anyone and change the assignment to blocks.

## Forcing an arm (internal testing and rehearsals only)

Either works only for a child who has no arm yet, and records them as `forced`:

- `ERIS_FORCE_ARM=adaptive` (or `fixed`) when starting the backend;
- `"policy": "fixed"` on `POST /reading-sessions`.

Asking for the other policy for a child who already has an arm is refused (409 `arm_conflict`).
To test the other arm, use another child.

**Before a demo:** without `ERIS_FORCE_ARM=adaptive`, a new child has an even chance of landing in
the fixed arm, which neither explores nor learns.

## Where it is stored

| Column | Meaning |
| --- | --- |
| `children.study_arm` | `adaptive`, `fixed`, or empty (no reading session yet) |
| `children.study_arm_source` | `random`, `forced`, or `backfilled` (was reading before arms existed) |
| `children.study_arm_assigned_at` | When it was assigned |
| `reading_sessions.policy` | The policy that session ran under |

## For the analysis (EVAL-3)

Compare **randomised children only**. `forced` and `backfilled` children were not assigned by chance.

```sql
SELECT c.study_arm, c.id AS child_id, s.id AS session_id,
       r.error_type, r.intervention_id, r.outcome, r.reward
FROM children c
JOIN reading_sessions s ON s.child_id = c.id
LEFT JOIN intervention_records r ON r.reading_session_id = s.id
WHERE c.study_arm_source = 'random'
ORDER BY c.study_arm, c.id, s.id, r.position;
```

`reward` is 1 when the same kind of mistake did not come back in the next segment, 0 when it did,
and empty when that could not be told. It describes one moment, not reading progress.

## The comparison report

> **As of 2026-12-08 there is no comparison yet.** No child is in the fixed arm and no child has
> been randomised. Running the report now only shows that the measurement works.

```bash
python scripts/compare_study_arms.py                   # print it
python scripts/compare_study_arms.py --out REPORT.md   # also save it
```

It reads the database in `DATABASE_URL` and changes nothing. Per arm it gives:

| Measure | What is counted |
| --- | --- |
| Recovery | Help followed by no repeat of that error type within the recovery window, out of all scored help. |
| Recurrence (**provisional, pending team sign-off**) | The same error type heard again after the window in that session, and again in the child's next session. |
| Accuracy | Words heard as written, by the child's 1st, 2nd, ... session. |
| Reading speed | Words per minute (words in the sentence, less those left out), by session. |

**Recurrence is provisional.** The ticket did not define it. This definition looks only past the
recovery window, so that it is not just the opposite of the recovery rate. The team has not
agreed it yet.

Reading speed comes from two numbers stored with each recorded sentence (`reading_segments`):

- `speech_ms`: first to last word heard. The speech worker sends it, so restart a worker that was
  started before this was added.
- `recording_ms`: the whole recording. It includes the quiet before the child starts and at least
  `reading_speech.end_silence_s` of quiet at the end, so speed from it reads much lower.

Sentences read before these were stored have no speed, and it cannot be filled in later.
`reading_events` is not used: it holds assessment results only. The first part of the report is randomised children only;
the second is every stored session and is not a comparison. No significance test is run.
