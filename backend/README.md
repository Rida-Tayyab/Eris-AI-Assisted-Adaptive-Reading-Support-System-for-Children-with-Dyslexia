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
