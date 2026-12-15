# src/reading-session/

The reading session (SCRUM-186): the child reads a story aloud, sentence by sentence, and the
backend chooses the supports. Open it with "Start reading" on `/result/<child id>`, which goes
to `/reading-session/<reading session id>`.

| File | What it is |
| --- | --- |
| `runner.ts` | Pure reducer: which call to make, whether the microphone is on, which screen to show |
| `useReadingSession.ts` | Makes the calls, runs the recorder (`src/audio/`), the timers and the app's voice |
| `ReadingSession.tsx` | Maps each view to a screen |
| `supports.ts` | Where a support is shown: on the next sentence, never the one just read |
| `display.ts` | How a support changes a word or a sentence (syllable parts, letters, chunks) |
| `pacing.ts` | Screen timings (not decisions) |
| `start.ts`, `StartReadingButton.tsx` | "Start reading": a new session, or the one left open |
| `screens/` | The story page (its picture, `StoryPicture.tsx`, and the sentence) under a bar of controls; the end |

## Past reading, for grown-ups (RS-3)

"Check results" on `/result/<child id>` opens the results (`/grown-ups/<child id>`), which
has a "Reading history" button to `/history/<child id>` (`app/history/`), a page of figures that
is for adults. It lists the child's reading sessions, newest first, from
`GET /reading-sessions?child_id=`. Each shows the story, the date, the words read as written, the
sentences read and how often help was selected. "Selected", not "shown": help chosen after the
last sentence, or for a word the next sentence does not have, never reaches the screen. The server
reads all this from what it already stores, so it is still there after a reload. A session left
part way is listed as "Not finished".

"Words read as written" is counted as the speech pipeline counts a correct word
(`backend/app/interventions/history.py`). A sentence the word recogniser did not run on is not
counted, and a sentence read again counts once. No reading speed is shown.

## The flow (hands-free)

1. `GET /reading-sessions/{id}/passage`: the sentences, each word numbered as the speech
   pipeline numbers it, with its phones.
2. Each sentence is shown as a picture-book page: its page's picture (`image_url`, from the
   backend; none if it has none or it cannot be loaded) as big as the screen allows, the sentence
   in Lexend under it, and a slim bar on top (progress, "Hear it again", "I'm listening…"). It is
   listened to at once. The take ends by itself after `reading_speech.end_silence_s` (3 s) of quiet
   once the reader has spoken (`src/audio/levels.ts`). That is longer than a hesitation
   (`asr.hesitation_onset_ms`, 2 s), so a pause on a hard word is recorded, not cut off. Then
   `POST /reading-sessions/{id}/segments/listen` with the sentence's own `segment_id`.
3. A few kind words ("Nice, let's keep going!"), then the next sentence. Nothing on screen says how
   a sentence was read.
4. After the last sentence, `POST /reading-sessions/{id}/close`, then "You read the whole story!".

The microphone is off whenever the app speaks (the first instruction, "Hear it again", a tapped
sound cue, a popup), so a take never holds the app's own voice; a fresh take starts after.

## Supports

A support chosen after sentence N is shown with sentence N+1, where the engine looks for its
effect:

- a word cue goes on that word in the next sentence. Syllable and word-part highlights also go on
  every multi-syllable word there, and letter marks on every word with b, d, p or q; failing
  those, on the words with the same sound as the one heard (the passage route's phones);
  failing that, it is not shown at all (never a word on its own before the sentence; the engine
  is not told, so it scores that reading as if the cue had been shown). A sound cue (target
  sound, whole word) is never played by itself: the word carries a speaker and plays when tapped;
- a layout or pacing support (spacing, bigger text, shorter chunks, moving or paced highlight)
  is on from the next sentence onwards. The moving highlight follows the reader's voice.

The labels the backend sends are for adults and are never shown to the child.

## What the runner handles

| What happens | The app does |
| --- | --- |
| No voice for `silenceMs` | A gentle prompt; the take starts afresh (an empty take is never sent) |
| `413 recording_too_long`, `415 not_wav`, `422 analysis_failed` | "One more time? I didn't catch that." then listens again (nothing was stored) |
| `503 speech_unavailable` | "Please wait, getting ready" with a retry button; the child reads the sentence again |
| `404`, `409 session_not_in_progress` | "Let's ask a grown-up" with a button back home |
| No microphone (refused, missing, or a phone) | "Let's ask a grown-up to turn on the microphone." with a retry button |
| anything else (network, timeout, a reply the app cannot read) | "Let's try that again" with a retry button |

A retry never sends a recording again by itself. The sentence keeps its `segment_id`, so if a
reading did reach the server before its reply was lost, the stored result comes back instead of
a second reading being counted.
