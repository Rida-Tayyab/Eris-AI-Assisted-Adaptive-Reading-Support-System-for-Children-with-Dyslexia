# Eris – Assessment Module
Project: adaptive reading assistant for children with reading difficulties (FYP).
This repo currently covers ONLY the adaptive assessment module.

Stack: Python 3.11, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 (Docker), pytest. Frontend: Expo (React Native), TypeScript.

Rules:
- All decision thresholds live in assessment_config.json; never hard-code them.
- The stage state machine must be pure logic (no DB or ASR calls) so it is unit-testable.
- Every response is scored (correct or wrong). For a spoken item or passage, the first time nothing is heard, nothing is stored and the child is asked to move closer; the second time it counts as wrong (reason=no_response). Exception: no speech at all in a whole stage is treated as a microphone problem: the session ends as insufficient_data and the learner profile is not changed.
- Mic check: on too_quiet nothing is stored and the child tries again, with no limit on tries. Stage 1 is served only after a passed mic check. This and the move-closer try above are ASM-9; until it is built, the backend still ends the session on a silent mic check (technical_stop.stop_on_silent_mic_check).
- Do not store raw audio unless the DEBUG_STORE_AUDIO flag is set and child.consent_audio is true.
- The assessment outputs three things: reading profile (5 levels), skill profile, error profile.
- Error types: phonological_substitution, visual_reversal, whole_word_guessing, hesitation, repetition, omission.
- This is not a diagnostic tool. Do not use diagnostic language in the UI or code comments.
- Run `pytest -q` and `ruff check .` before declaring any task done.
- Child-facing UI (mobile/): read mobile/DESIGN.md first. It has the colour, type, wording and no-skip rules.

## Run it (from the repo root)
Use one terminal per long-running process. Windows PowerShell: use the `backend\.venv\Scripts\activate` form and `$env:NAME = "x"` for variables.

Environment (first time only, then just the `docker compose` line):
```bash
cp .env.example .env
docker compose up -d db                              # Postgres 16 on localhost:5432
python -m venv backend/.venv
source backend/.venv/bin/activate                    # Windows: backend\.venv\Scripts\activate
pip install -r backend/requirements-dev.txt
pip install -e . --no-deps                           # the intervention engine (needed for pytest)
npm --prefix mobile install
```

Backend (http://localhost:8000/health):
```bash
source backend/.venv/bin/activate                    # Windows: backend\.venv\Scripts\activate
cd backend
alembic upgrade head                                 # create or update tables
python -m app.seed                                   # load the content bank
uvicorn app.main:app --reload
```

Frontend (http://localhost:8081, must be this exact port):
```bash
npm --prefix mobile run web
```

Checks: `pytest -q` and `ruff check .` from the root; `npm --prefix mobile run lint`, `run typecheck` and `test` for the app.
