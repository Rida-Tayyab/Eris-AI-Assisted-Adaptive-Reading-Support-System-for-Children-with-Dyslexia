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
| `EXPO_PUBLIC_FAKE_API` | off | `1`: scripted replies, no backend or speech worker needed. Development only (`npx expo start`): a production build ignores it |

To change it, copy `.env.example` to `.env.local` and restart `npx expo start`. These values are
built into the app and anyone can read them, so never put a secret in an `EXPO_PUBLIC_` variable.

The backend only accepts browser calls from the origins in `ERIS_APP_ORIGINS` (comma-separated;
default `http://localhost:8081,http://127.0.0.1:8081`). If you open the app at another address or
port, add it there and restart the backend; otherwise the app shows the connection error.

On a phone, `localhost` means the phone itself: set `EXPO_PUBLIC_API_URL` to the laptop's
network address and start the backend with `--host 0.0.0.0`.

## API client

`src/api/client.ts` has one function per route and throws `ApiError` (`status`, `code`,
`message`). After a backend route, a time limit, the grade table or the oldest age changes, start the backend and run:

```bash
npm run gen:api     # rewrites src/api/schema.ts and src/api/limits.ts; commit both
```

Every type in `src/api/client.ts` comes from `schema.ts`, so the app's calls always match the real
backend routes (children, assessment, reading sessions). The mic check and listen calls use the
ASM-9 routes: the app sends no audio; the server listens on its own microphone
and answers with the next step (or "move closer" when nothing was heard).

## Screens

| Route | Screen |
| --- | --- |
| `/` | Connection check, then "Choose a reader" |
| `/children` | Pick a child: no finished assessment opens `/assessment/:childId`, otherwise `/result/:childId` |
| `/children/new` | Add a child (name, birth date, grade, audio consent), then their assessment |
| `/assessment/:childId` | The assessment, starting with the mic check. Listen and say is built; the other item screens are placeholders until FE-8 to FE-10 |
| `/result/:childId` | The child's end screen: "You did it!" (no level, no figures), "Start reading" (opens the child's reading session) and a "Check results" button |
| `/grown-ups/:childId` | For grown-ups (`?sessionId=` picks the session, otherwise the one behind the child's current profile): reading level, what to practise, a bar per skill ("not checked" when not reached), top error types and the reading set-up. Links to the reading history. The wording tables are in `src/strings/en.ts` (`grownUps`); the logic is `src/grown-ups/summary.ts` |
| `/reading-session/:sessionId` | The story, read aloud sentence by sentence, hands-free ([`src/reading-session/README.md`](src/reading-session/README.md)) |

The reading screen records from the browser microphone on Expo web (`src/audio/recorder.web.ts`);
recording on a phone is its own ticket, so there it asks for a grown-up. It needs the speech-model
worker running (backend README, "Recorded segments").

Until ASM-13 exists, run with `EXPO_PUBLIC_FAKE_API=1`: the fake API has two sample children (Sam
without an assessment, Mia with one). Children you add last until the page is reloaded. Against
the real backend the list shows a "could not get the list" message.

With `EXPO_PUBLIC_FAKE_API=1` the home screen also shows a button that runs a whole sample
assessment, one item of every type. Its first mic check answers "too quiet", the second passes.
Apart from the mic check and listen and say, the item screens are placeholders for now; see
[`src/assessment/README.md`](src/assessment/README.md).

## Checks

The same ones **Mobile CI** (`.github/workflows/mobile-ci.yml`) runs, from `mobile/`:

```bash
npm run lint
npm run typecheck
npm test                      # Jest + React Native Testing Library
```

Add packages with `npx expo install <name>`, which picks the version that fits this Expo SDK.

## Design rules

Before building anything a child sees, read [`DESIGN.md`](DESIGN.md).

## Folders

```
mobile/
  app/             screens (Expo Router: each file is a route)
  src/api/         calls to the backend
  src/components/  shared child-friendly UI kit (see DESIGN.md)
  src/theme/       colours, sizes, spacing, motion
  src/assessment/  the assessment runner and its screens
  src/strings/     all UI text, in one place (en.ts)
  __tests__/       tests (not inside app/, which would make them screens)
```
