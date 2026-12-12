# Design rules for the child-facing app (mobile/)

Read this before you add or change anything a child sees.

The look comes from the "ERIS Reading Screen - Claymorphism Prototype" (icy blue theme): soft
rounded clay shapes, double shadows, blue gradients, Baloo 2 and Nunito, and the mascot Pip.
This file is the record of it in the repo.

Eris is a reading assistant for children with reading difficulties. It is **not a diagnostic tool**.
The screens are used by young children, often with an adult nearby, so everything is big, calm and
kind.

## Hard rules

1. **No scores, "wrong" marks, red or crosses are ever shown to the child.** Feedback is neutral:
   "Nice, let's keep going!". Nothing the app shows says whether an answer was right.
2. **No diagnostic language** in UI text or code comments. Banned words (checked by
   `__tests__/strings.test.ts`): dyslexia, disorder, diagnosis, deficit, impairment, disability,
   wrong, incorrect, fail, score (and longer forms of them). Add a word to `BANNED` in the test, not
   to the app.
3. **All UI text lives in `src/strings/en.ts`.** Components and screens import `strings` from
   `src/strings`; they never write text inline. The banned-word test scans every file in
   `src/strings/`, so keep comments there free of banned words too.
4. **No skip button.** The assessment has no "skip" option. Do not add skip UI. (The backend still
   knows the `skipped` status; the app simply does not offer it.)
5. **An unscorable answer is never treated as wrong.** If the audio could not be scored, the app
   asks gently to try again ("One more time? I didn't catch that."). It never says the child failed.
6. **Do not hard-code thresholds** (pass marks, timings that decide levels, counts). Decisions stay
   in the backend (`assessment_config.json`); the app only shows what the API sends.
7. **Meaning is never carried by colour alone.** "Selected" = blue gradient **and** a tick badge.
   Shape or text always backs up colour (works for colour-blind children).
8. **Tap targets are at least 64 pt.** Tiles, buttons and the speak button are bigger (see below).
9. **Respect "reduce motion".** All animation goes through `useLoop` in `src/theme/motion.ts`, which
   stays still when the device asks for less motion, and until that setting is known.

## Colours

Defined once in `src/theme/tokens.ts` (`standardPalette`, `highContrastPalette`). Never write a hex
value in a component; read it with `useTheme().colors`. (Pip's drawing keeps its own colours.)

| Token | Standard | Used for |
| --- | --- | --- |
| `background`, `backgroundTop`, `backgroundBottom` | `#EAF4FB`, `#EAF7FF`, `#DCEEFA` | Screen gradient |
| `surface` | `#F3FAFE` | Cards, tiles, secondary buttons |
| `sunken` | `#DCEEFA` | Disabled controls, dots still to come |
| `text` / `textMuted` | `#1F3A4D` / `#5C7A8C` | Text / small labels |
| `accent`, `accentLight` | `#4FB6E8`, `#8FD4F2` | Gradient on primary buttons, selected tiles, mic |
| `accentDeep` | `#1E88C7` | Secondary button text, deeper sound bars |
| `accentSoft` | `#D7EFFA` | Listening rings, top blob |
| `success` | `#52C7A0` | The tick badge on a selected tile **only** |
| `warm` | `#FFEFC2` | Bottom blob |
| `shadowLight` / `shadowDark` | white 85% / `rgb(158,195,219)` 55% | Clay shadows |

- **No red or strong orange** on anything about the child's answers. They read as errors.
- The green tick badge means **"picked"**, never "correct". Do not use green anywhere else, and do
  not show it as a result.
- **High contrast** (`highContrast` option): white background, black text, deeper blues, black
  edges round the shapes, no blobs.
- **Known limit:** in the standard look, white text on the light blue gradient is faint (about
  2:1), as the prototype draws it. High contrast passes 4.5:1 and the theme test checks it. Do not
  put instructions or words the child must read on the gradient in the standard look.

## Clay shapes

From `useTheme().shadows` (CSS `boxShadow` strings): `raised` (tiles, cards), `accent` (buttons),
`sunken` (disabled, pressed-in), `small` (badges, dots), `large` (big reading cards).
Gradients come from `<AccentFill />`; screens sit on `<ScreenBackground>`. On web, anything drawn
over an `AccentFill` that is not a View or Text (an SVG icon) must be wrapped in a View.

Radius: tiles 20, buttons 22, speak button 26, cards and popups 30.

## Type

Fonts: **Baloo 2** (headings, letters, words, buttons), **Nunito** (instructions, labels) and
**Lexend** (the story's text on the reading screen: wide, plain letters made for reading),
bundled with the app and loaded in `app/_layout.tsx`. Text always uses `<AppText variant="...">`.
Do not add `fontWeight`; the weight is part of the font name.

| Variant | Size | Used for | Minimum rule |
| --- | --- | --- | --- |
| `letter` | 36 | A single letter, letter tiles | at least 32 |
| `word` | 32 | A word the child reads | at least 24 |
| `story` | 32 | A story sentence on the reading screen, and the assessment's passage (Lexend, tall lines) | at least 24 |
| `choiceWord` | 24 | Text inside a word tile | at least 24 |
| `title` | 22 | Headings, "I'm listening…" | |
| `instruction` | 20 | Instructions and messages | |
| `button` | 18 | Button labels | |
| `label` | 13 | Small labels such as "Part 2" | not for anything the child must read |

The prototype draws tile letters at 30 and words at 22; ours are larger to meet the minimums.
**Wide letter spacing** (`wideSpacing`): 0.12 em instead of 0. Nothing turns it on yet (an adult
setting is still to be built).

## Tap targets

Tiles 84, buttons 64 high and at least 140 wide, speak button 72. The floor is 64; the theme test
enforces it. The prototype's small 40–48 icon buttons (back, close, repeat) must be at least 64
when they are built.

## Components (`src/components`)

Import from `src/components` (barrel file). Each one reads the theme, takes its text from
`src/strings`, and has tests in `__tests__/components.test.tsx`.

| Component | What it is | Notes |
| --- | --- | --- |
| `AppText` | The only text element to use | `variant`, `muted`, `color`, `center` |
| `ScreenBackground` | Icy gradient with two soft blobs | Wrap every child screen in it |
| `BigButton` | Clay button, `primary` (gradient) or `secondary` (outline) | No "skip" variant |
| `ChoiceTile` | Clay answer tile, `kind="letter" \| "word"` | Selected = gradient + tick badge |
| `ProgressDots` | "Part 2" and one dot per item | Takes the API `progress` object |
| `ListeningIndicator` | Mic in pulsing rings, sound bars, "I'm listening…" | `active`; `compact`: one low row (the reading page's bar). Not a button. |
| `ThinkingIndicator` | Card with Pip, bouncing dots, "Let me think…" | `visible`. No numbers or spinner. |
| `ThinkingDots` | The bouncing dots alone | Under a wait message that is already on screen. Hidden from screen readers. |
| `FriendlyPopup` | Pip with a gentle message, in a modal | Reads itself aloud when it opens |
| `SpeakButton` | Reads `prompt.tts_text` with `expo-speech` | `compact` is the square gradient button |
| `Pip` | The mascot | Decoration; hidden from screen readers |

### ProgressDots and the API

The backend sends `progress: { stage, item_number, items_in_stage }`. `item_number` is 0 during the
practice round (no dot is current), then 1, 2, … Finished items are solid blue dots, the current one
is a longer gradient pill, the rest are pressed-in. There is no "skipped" dot because there is no
skip. Long rows wrap. During the practice round screen readers hear only "Part 1".

### Read-aloud

- The screen reads the instruction (`prompt.tts_text`) automatically when an item appears. That is a
  screen's job, not `SpeakButton`'s.
- **Every item screen has a `SpeakButton`** so the child can hear it again. The exception is while
  the microphone is open: pass `replay={false}` to `ItemFrame` and call `stopReading()` before the
  microphone opens, so the app does not hear itself.
- **The microphone opens only when the app is quiet.** `ItemFrame`'s `onRead` says when the item
  has been read out; anything else that waits for the voice uses `whenQuiet` in `src/speech.ts`.
- `FriendlyPopup` reads its own title and message when it opens.
- **All read-aloud goes through `readAloud` in `src/speech.ts`.** Do not call `expo-speech` directly:
  it queues readings, and its `stop()` silences whoever is speaking. A new reading replaces the old
  one, and the function `readAloud` returns stops only that reading.

## Grown-up screens

The results (`app/grown-ups/`) and the reading history are for adults, so they may show figures,
and the way in is the "Check results" button on the child's end screen. That button is a plain tap,
so the screens behind it are meant for an adult to open. The child's end screen itself shows no
level, no skill and no percentage. On the results, a skill that was not reached says "not checked", never 0, and a bar
always has its percentage written next to it. Levels, focus and error types are put into plain words
by the tables in `src/strings/en.ts` (`grownUps`), typed by the API's values.

## Wording

- Speak to the child in short, warm sentences. Never blame the child or the microphone.
- Good: "Nice, let's keep going!", "Let me think…", "I'm listening…", "Let's get a bit closer",
  "One more time? I didn't catch that."
- Avoid: "Correct/Incorrect", "Wrong", "Good job, you got it right", "Failed", scores, percentages,
  anything about what the child "has" or "cannot do".
- Strings are keyed by meaning (`strings.moveCloser.title`), not by position.

## Accessibility checklist for a new component

- [ ] `accessibilityRole` and an `accessibilityLabel` that comes from `strings`
- [ ] `accessibilityState` for selected / disabled / busy
- [ ] Tap target at least 64 pt
- [ ] Looks right with `wideSpacing` and `highContrast`
- [ ] Animation uses `useLoop` (stops when motion is reduced)
- [ ] Meaning is not colour-only
- [ ] A test in `__tests__/`

## Where things are

```
mobile/
  DESIGN.md                this file
  src/theme/tokens.ts      colours, fonts, sizes, shadows (the place for raw values)
  src/theme/index.tsx      ThemeProvider, useTheme, createTheme
  src/theme/motion.ts      useLoop, useReducedMotion
  src/speech.ts            readAloud, the app's one voice
  src/components/          the kit (see table above)
  src/strings/en.ts        all UI text
  __tests__/               theme, strings (banned words) and component tests
```
