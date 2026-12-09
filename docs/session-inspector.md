# Session inspector (RS-4)

A read-only page for researchers and demos. It shows, for one reading session, what the adaptive
loop noticed in each segment, which help it chose and why, and how that help turned out. The
child's app never shows it, and it is not built into the app.

## Show it in a demo

1. Start the backend with the flag on. It is off by default; when off, these paths do not exist.

   ```powershell
   $env:ERIS_ADMIN_TRACE = "1"
   cd backend
   uvicorn app.main:app --reload
   ```

   ```bash
   ERIS_ADMIN_TRACE=1 uvicorn app.main:app --reload
   ```

2. Run a reading session as usual (the app, or the API).
3. Open <http://localhost:8000/admin/reading-sessions>, pick the session, and read down the page.
   The page for one session is `/admin/reading-sessions/<id>/trace`; the same data as JSON is at
   `/admin/reading-sessions/<id>/trace.json`.

The page can be opened while a session is still running; refresh to see the next segment.

Each session shows its selection policy. A **fixed baseline** session (a child in the fixed study
arm, [study-arms.md](study-arms.md)) is labelled at the top: it neither explores nor learns, so it
has results but no estimates or options to compare. Arms are drawn at random, so for a demo of the
adaptive loop start the backend with `ERIS_FORCE_ARM=adaptive`.

There is no login. The flag is the gate, so use it on the demo laptop only, never on a server
that children's devices can reach.

## What the page says, per segment

| Part | Meaning |
| --- | --- |
| What Eris noticed | The reading patterns found in that segment, with the word and how sure the detection was. They describe that reading, not the child. |
| Eris chose "…" | The help it picked for a pattern. |
| Why | **Best-known choice**: the help with the highest estimated success for this child. **A deliberate try of something new**: a random pick, made some of the time (the share is the session's setting) so Eris keeps learning. |
| Options Eris compared | Every eligible help and its estimated success when the pick was made. |
| Result | After help, Eris checks the next segment. Same kind of mistake gone: it seemed to work. Back again: not this time. Showed up only faintly: unclear (nothing is learned from it). Session ended first: unknown. |
| Noticed, no help given | A detected pattern that got no help, with the rule that held it back (help for it is switched off, the detection was not clear enough, or another pattern went first). |

"Estimated success" starts from the published evidence and moves a little after each result. The
result check looks at one moment (the next segment): it is a rough signal, not a measure of reading
progress.

## Where it comes from

The loop keeps a log of its own picks in the controller state that is already saved after every
segment (`reading_sessions.controller_state_json`, key `state.trace`), so there is no extra table.
`app/interventions/trace.py` joins it with the stored segments; `trace_page.py` writes the page.
A session that ran before this log existed still opens, shows what was chosen, and says that the
reasons were not recorded.

Only word-level results are shown. No audio is stored or shown.
