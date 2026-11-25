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

## Checks

From the repo root:

```bash
pytest -q
ruff check .
```

## Demo: a scripted reading session (SCRUM-133)

From `backend/`, with Postgres up:

```bash
python -m demo.reading_session                 # wipes + migrates eris_demo, runs, stops
python -m demo.reading_session --keep-serving  # same, then leaves the server on :8765
python -m demo.reading_session --web           # wipes + seeds, then the storybook page
                                               # at http://127.0.0.1:8765/demo/ (SCRUM-147)
```

With `--web` the browser drives the session through the real API, one sentence per click,
and shows the same interventions as the terminal run. Reloading mid-story starts a new
session on the saved learner state (the page says so); re-run `--web` for the clean run.
The page's JavaScript tests run under `node --test` from pytest.

`--web --mic` adds "Read it yourself" (SCRUM-149): the viewer reads each sentence into the
microphone and the real speech models find the errors. The models run in their own process
(`demo/asr_worker.py`) on the repo-root `.venv`, which has torch/NeMo; they load once at
start. If the system drive is short of space, pass `--model-temp-dir D:\somewhere` (NeMo
unpacks its checkpoint there). Audio is kept in memory only, never stored. The real-model
test is opt-in: `ERIS_MODEL_TESTS=1 pytest -q backend/tests/test_demo_live_mic.py`.

It reads PASS_001 from `../passage_library/` sentence by sentence with scripted candidate
errors, through the real HTTP API, and prints each intervention and what Postgres stored.
Only a database whose name contains `demo` is ever wiped. Every fresh run prints the same
sequence fingerprint.

## Layout

```
backend/
  app/
    main.py        FastAPI app, /health
    config.py      env settings + assessment_config.json loader (stub)
    db/            models.py (Base), session.py (engine + session from DATABASE_URL)
    assessment/    engine (Day 2)
    speech/        ASR and error analysis (Day 3)
    api/           routers
    seed/          content bank (D1-4)
  alembic/         migrations
  tests/
  assessment_config.json
```
