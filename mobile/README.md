# Eris app (mobile/)

The child-facing app: Expo (SDK 58), React Native, TypeScript (strict), Expo Router. For now it
runs in the browser on the same laptop as the backend (Expo web). The code stays React Native,
so moving to a phone later changes the API address.

You need Docker, Python 3.11 and Node 24 (what CI uses; 22.13 or newer also works).

## Start everything

Run each part in its own terminal. Commands start from the repo root.

### 1. Database

```bash
cp .env.example .env          # first time only
docker compose up -d db       # Postgres 16 on localhost:5432
```

### 2. Backend

```bash
python -m venv backend/.venv                       # first time only
source backend/.venv/bin/activate                  # Windows: backend\.venv\Scripts\activate
pip install -r backend/requirements-dev.txt        # first time only
pip install -e . --no-deps                         # first time only: the intervention engine

cd backend
alembic upgrade head          # create or update the tables
python -m app.seed            # load the content bank
uvicorn app.main:app --reload # http://localhost:8000/health
```

### 3. Speech-model worker (optional)

The home screen does not need it. Only recorded reading segments
(`/reading-sessions/{id}/segments/listen`) do. It runs on the **repo-root** `.venv`, which has
the model libraries (torch, NeMo), not on `backend/.venv`:

```bash
.venv/Scripts/python backend/app/speech/worker.py --port 8766   # macOS/Linux: .venv/bin/python
```

Then start the backend with `ERIS_ASR_URL` set to the worker:

```bash
ERIS_ASR_URL=http://127.0.0.1:8766 uvicorn app.main:app --reload
```

PowerShell: `$env:ERIS_ASR_URL = "http://127.0.0.1:8766"`, then run `uvicorn`. More in
[`backend/README.md`](../backend/README.md).

### 4. App

```bash
cd mobile
npm install                   # first time only
npx expo start --web          # or: npm run web  ->  http://localhost:8081
```

The home screen calls `/health` and shows **connected**, or an error if the backend is down.
Reload the page to check again.

## Settings

| Variable | Default | What it is |
| --- | --- | --- |
| `EXPO_PUBLIC_API_URL` | `http://localhost:8000` | Where the app finds the backend |

To change it, copy `.env.example` to `.env.local` and restart `npx expo start`. These values are
built into the app and anyone can read them, so never put a secret in an `EXPO_PUBLIC_` variable.

The backend only accepts browser calls from `http://localhost:8081` (`APP_ORIGINS` in
`backend/app/main.py`). Open the app at exactly that address. If Expo offers another port
because 8081 is busy, free 8081 instead; otherwise the app shows the connection error.

On a phone, `localhost` means the phone itself: set `EXPO_PUBLIC_API_URL` to the laptop's
network address and start the backend with `--host 0.0.0.0`.

## Checks

The same ones **Mobile CI** (`.github/workflows/mobile-ci.yml`) runs, from `mobile/`:

```bash
npm run lint
npm run typecheck
npm test                      # Jest + React Native Testing Library
```

Add packages with `npx expo install <name>`, which picks the version that fits this Expo SDK.

## Folders

```
mobile/
  app/             screens (Expo Router: each file is a route)
  src/api/         calls to the backend
  src/components/  shared UI pieces
  src/assessment/  runner logic (empty for now)
  src/strings/     all UI text, in one place
  __tests__/       tests (not inside app/, which would make them screens)
```
