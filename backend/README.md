# Eris assessment backend

FastAPI + SQLAlchemy 2 + Alembic on PostgreSQL 16. Decision thresholds live in
`assessment_config.json`, never in code. See `../CLAUDE.md` for the project rules.

## Quick start

From the repo root:

```bash
cp .env.example .env                       # then adjust if needed
docker compose up -d db                    # Postgres 16 on localhost:5432 (waits for healthy)

python -m venv backend/.venv
source backend/.venv/bin/activate          # Windows: backend\.venv\Scripts\activate
pip install -r backend/requirements-dev.txt

cd backend
alembic upgrade head                       # no tables until D1-3; checks the connection and wiring
uvicorn app.main:app --reload              # http://localhost:8000/health, docs at /docs
```

## Running checks / CI

Every pull request and every push to `main` runs **Backend CI**
(`.github/workflows/backend-ci.yml`): `ruff check .`, then the full test suite against a real
Postgres 16, with the Python version in `.python-version`. Merging is blocked when it fails
(once a repo admin requires the "Backend CI" status check on `main`).

Run the same checks locally, from the repo root (where `pytest.ini` and `ruff.toml` live; from
inside `backend/`, `backend/alembic` would shadow the alembic package):

```bash
docker compose up -d db                    # Postgres 16; also creates the eris_test database
pip install -r backend/requirements-dev.txt
pip install -e . --no-deps                 # the intervention engine, without model libraries

ruff check .
pytest -q -rs                              # -rs lists every skipped test and why
```

To reproduce a CI run exactly, set `CI=true` first: a missing database then **fails** the run
instead of skipping the database tests (migrations, seed loader, API, reading sessions).

```bash
CI=true TEST_DATABASE_URL=postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris_test \
  pytest -q -rs
```

PowerShell:

```powershell
$env:CI = "true"
$env:TEST_DATABASE_URL = "postgresql+psycopg://eris:eris_dev_password@localhost:5432/eris_test"
pytest -q -rs
Remove-Item Env:CI, Env:TEST_DATABASE_URL
```

In a green run the `-rs` summary shows only the opt-in speech-model test as skipped
(`ERIS_MODEL_TESTS=1` runs it locally). Any "Postgres test database not reachable" line means
the database tests did not run.

## Internal dev/debug tool: scripted reading session (no microphone)

`backend/demo/` is an internal dev/debug tool, not part of the product: the app's reading
screen is `mobile/src/reading-session/` (SCRUM-186). From `backend/`, with Postgres up:

```bash
python -m demo.reading_session                 # wipes + migrates eris_demo, runs, stops
python -m demo.reading_session --keep-serving  # same, then leaves the server on :8765
python -m demo.reading_session --web           # wipes + seeds, then the storybook page
                                               # at http://127.0.0.1:8765/demo/ (SCRUM-147)
```

It reads PASS_001 from `../passage_library/` sentence by sentence with scripted candidate
errors, through the real HTTP API, and prints each intervention and what Postgres stored.
Only a database whose name contains `demo` is ever wiped. Every fresh run prints the same
sequence fingerprint.

With `--web` the browser drives the session through the real API, one sentence per click,
and shows the same interventions as the terminal run. Reloading mid-story starts a new
session on the saved learner state (the page says so); re-run `--web` for the clean run.
The page's JavaScript tests run under `node --test` from pytest.

A support chosen after a reading is shown with the next one, which is where the engine
scores it (SCRUM-151): a word cue on that word if the next reading has it, otherwise on its
own just before it (a sound plays to the end); a layout or pacing support from the next
reading on. With the microphone, a retake of the same sentence is that next reading. A
support chosen after the last sentence has nothing to be shown with; the summary says so.

## Reading aloud on the dev/debug page: `--web --mic` (SCRUM-149)

`--web --mic` adds "Read it yourself" (SCRUM-149): the viewer reads each sentence into the
microphone and the real speech models find the errors. The models run in their own process
(`app/speech/worker.py`) on the repo-root `.venv`, which has torch/NeMo; they load once at
start. If the system drive is short of space, pass `--model-temp-dir D:\somewhere` (NeMo
unpacks its checkpoint there). Audio is never stored. The real-model test is opt-in:
`ERIS_MODEL_TESTS=1 pytest -q backend/tests/test_demo_live_mic.py`.

## The passage a reading session reads (SCRUM-186)

Starting a reading session picks a passage from `../passage_library/` by the learner's
`passage_level` (1 to 4 map to the library's four levels, in `reading_profiles` order; no level
yet, or below 1, gives the first; above 4 the last): the first passage of that level the child has
not read, else the one read longest ago. It is stored on the session (`passage_id`).
`GET /reading-sessions/{id}/passage` gives its sentences, each with `segment_id` and its word
tokens (numbered as `eris.pipeline.split_reference` numbers them, with eSpeak NG phones, or
`null` without eSpeak NG). eSpeak NG runs once per word, so a passage's first lookup takes
seconds (up to about 25 s); the server looks every passage up in a background thread at startup
(about two minutes, the API usable meanwhile; `ERIS_WARM_PHONES=0` turns it off, as the tests do),
and the app waits up to 60 s for this route. Each sentence also has `image_url`, the picture of
the page it starts on (a sentence running over a page turn takes the first page), served from
`passage_library/images/` at `/passage-images/`; `null` for a passage without pages.

## Recorded segments: the speech-model worker (SCRUM-150)

`POST /reading-sessions/{id}/segments/listen` takes a recorded segment - JSON
`{segment_id, reference_text, wav_base64}`, the WAV 16 kHz mono 16-bit PCM - runs it through
the speech models, and submits the errors found exactly as `/segments` does. Its response is
`/segments`' response plus `analysis` (status `final`/`degraded`, transcript, errors; `null`
when the segment id was already stored and its result is returned instead). A retake of a
sentence needs a new `segment_id`.

The models run in their own process on the repo-root `.venv` (the backend env has no
torch/NeMo). Start it from the repo root, then point the API at it:

```bash
.venv/Scripts/python backend/app/speech/worker.py --port 8766   # loads the models once
ERIS_ASR_URL=http://127.0.0.1:8766 uvicorn app.main:app          # from backend/
```

Without `ERIS_ASR_URL` the route answers 503. Limits are `reading_speech` in
`assessment_config.json` (recording length, worker timeout). Audio, transcript and reference
text are not stored; the pipeline's temporary WAV for NeMo is removed after each call.
Expect about 0.1 s plus 0.8 s per second of audio on CPU (measured in SCRUM-149).

Known limitation: one worker analyses one recording at a time, so readers reading at the same
moment queue behind each other, and a request still queued at the worker timeout gets 503.
Fine for a single child; real multi-user use needs more than one worker.

## End-to-end run on the laptop: assessment with the real models and microphone (ASM-12)

`scripts/assessment_live_run.py` drives one whole assessment through the API while you play
the child: it shows each step, you speak into the laptop microphone (the worker records; the
app never sends audio) or type a tap, and it writes a run log (level reached, time per stage,
what was heard for each answer, problems found) to `docs/asm-12-runs/`. Each run uses a new test
child, because the assessment runs once per child (ASM-10).

```bash
docker compose up -d db                                          # from the repo root
cd backend && alembic upgrade head && python -m app.seed && cd ..
<model python> backend/app/speech/worker.py --port 8766          # real models, laptop mic
ERIS_ASR_URL=http://127.0.0.1:8766 uvicorn app.main:app          # from backend/, other window
python scripts/assessment_live_run.py --goal s2 --reading        # backend env, third window
```

`--goal s1`..`s4` answers right until that stage, then badly on purpose so the child stops
there (`s4`: read the passage right but slowly); `s5` answers everything well. For each spoken
step, press Enter and speak only after `>>> SPEAK NOW` appears (`--speak-delay`, default 0.8 s):
the worker opens the microphone only when the request reaches it, about 0.5 s after Enter, so
anything said earlier is cut off. To test the
move-closer flow, press Enter and stay silent: once, then answer (nothing is stored the first
time); or twice (stored as wrong, `no_response`). Ctrl+C stops; run again with `--child-id` to
resume the same session. The script checks the repo and the temp folder for audio files
written during the run. Any threshold the run shows is wrong is changed only in
`assessment_config.json`.

## Layout

```
backend/
  app/
    main.py        FastAPI app, /health
    config.py      env settings + assessment_config.json loader (stub)
    db/            models.py (Base), session.py (engine + session from DATABASE_URL)
    assessment/    engine (Day 2)
    speech/        worker.py (speech-model worker, model env), client.py (API side)
    api/           routers
    seed/          content bank (D1-4)
  alembic/         migrations
  tests/
  assessment_config.json
```
