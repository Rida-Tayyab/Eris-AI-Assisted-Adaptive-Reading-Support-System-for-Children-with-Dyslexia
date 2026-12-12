# src/assessment/

The assessment runner (FE-5): the loop that drives every screen. Open it at
`/assessment/<child id>`.

| File | What it is |
| --- | --- |
| `runner.ts` | Pure reducer: which call to make next and which screen to show. No UI, no network |
| `useAssessment.ts` | Makes the calls the reducer asks for |
| `Assessment.tsx` | Maps each view to a screen |
| `screens/` | One file per screen. The mic check, `SpeechScreen` (listen and say) and `PassageScreen` (the story) are built; the question screen is still basic (FE-10). The end screen and the grown-ups' results are built (FE-11, below) |
| `screens/useListenFlow.ts` | The timing a spoken item and the passage share: the move-closer popup and listening again, "thinking" once the microphone must be closed, the kind words and the pause before the next step |

Decisions stay in the backend. The app holds no thresholds.

## Building a screen (FE-8 to FE-11)

Replace the placeholder file. An item screen gets `ItemScreenProps` (`screens/ItemFrame.tsx`):

- `step`: what the backend served. Each new step mounts a fresh screen.
- `actions.micCheck()`, `actions.listen()`, `actions.tap(option)`: send the answer. The app does
  not record: for the mic check and spoken items the server listens on its own microphone when
  the call is made, so call it when the child is ready. The runner fills in the item id, ignores
  a second send while a call is open, and shows the next step the server sends back (a tap asks
  for it).
- `stored` and `actions.carryOn()`: a passed mic check, a spoken word and the passage are the
  answers that wait. The screen says "We can hear you!", "Great!" or "Well done!", then calls
  `carryOn()` to show the next step from the reply.
- `busy`: a call is open.
- `notHeard`: goes up when nothing was heard. Nothing was stored; show the popup and send again.

## Tap and say-aloud items (FE-8)

Follows the assessment flow chart. A screen is chosen by `response_type`, so the backend decides:

| Item | Child does | Screen |
| --- | --- | --- |
| 1B | says the sounds of the word shown (`prompt.word`) | speech |
| 1C | says the sound of the letters shown (`prompt.grapheme`) | speech |
| 1E | hears the letter, taps one of b, d, p, q (2 x 2 grid) | tap |

The backend serves 1B and 1C as speech items from config 1.12.0 (ASM-14): 1B sends `prompt.word`
and `prompt.picture` with a spoken cue naming the word, and 1C sends `prompt.grapheme` with no
`prompt.audio` (the sound is the answer). They use the speech screen, as the fake API
(`api/fake.ts`) does.

## The end (FE-11)

`ResultScreen` shows the child's end screen (`screens/ChildEndScreen.tsx`): "You did it!", "Start
reading" and "Check results". It shows no level and no figures. "Check results" opens
`/grown-ups/<child id>?sessionId=<id>` (`app/grown-ups/`, logic in `src/grown-ups/`), which puts the
backend's profile into plain words. The wording tables are in `src/strings/en.ts` (`grownUps`).

## What the runner handles

| The server says | The app does |
| --- | --- |
| `session_in_progress` on start | Resumes that session (this is how reopening the app works) |
| mic check `passed` | "We can hear you!", then shows the next step from the reply |
| mic check `too_quiet` | Stays on the mic check: a gentle popup, then the same Start button |
| step `finished` | Calls `finish`, then shows the result screen |
| `503 speech_unavailable` | "Please wait, getting ready" with a retry button |
| `item_not_served`, `mic_check_not_due`, `session_finished` on an answer | Asks for the next item |
| `config_changed` | Closes the old session and starts a new one |
| `content_exhausted` | Closes the session and shows the result screen |
| `child_not_found`, `session_not_found`, `content_exhausted` on start | "Let's ask a grown-up" with a button back home (a retry would get the same answer) |
| anything else (network, timeout, a reply the app cannot read) | "Let's try that again" with a retry button |

Retry never sends an answer again by itself: it asks the server for the current item.
