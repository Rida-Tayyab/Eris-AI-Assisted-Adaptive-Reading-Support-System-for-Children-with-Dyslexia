import * as Speech from 'expo-speech';

import { CLIP_GAP_MS, playClips } from './clips';

// The app has one voice. All read-aloud goes through here, so that a new reading replaces the
// old one and a component can only stop the reading it started itself. expo-speech on its own
// queues readings, and its stop() silences whoever is speaking.

type Reading = { end: () => void };

let current: Reading | null = null;
const waiting = new Set<() => void>();

// Some speech engines never report that they are done (no voice installed, or a browser that
// stays silent). A reading is given up after this long: far more than a slow voice needs.
const READING_GRACE_MS = 4000;
const MS_PER_CHARACTER = 150;
// A recorded sound clip is under a second; this leaves room for a slow load.
const MS_PER_CLIP = 3000;

export const longestReadingMs = (text: string, clips = 0) =>
  READING_GRACE_MS + text.length * MS_PER_CHARACTER + clips * (MS_PER_CLIP + CLIP_GAP_MS);

/**
 * Calls `then` once, as soon as nothing is being read: at once if the app is already quiet. A
 * reading that replaces another keeps the wait going. The returned function cancels the wait.
 */
export function whenQuiet(then: () => void): () => void {
  if (!current) {
    then();
    return () => {};
  }
  waiting.add(then);
  return () => {
    waiting.delete(then);
  };
}

/** Silences whatever is being read, for example before the microphone opens. */
export function stopReading() {
  Speech.stop();
  current?.end();
}

// Who wants to know when the app starts and stops speaking (the reading screen turns the
// microphone off meanwhile, so it never records the app's own voice).
const listeners = new Set<(speaking: boolean) => void>();
const tell = (speaking: boolean) => listeners.forEach((listener) => listener(speaking));

/** Is the app reading something aloud right now? */
export const isReadingAloud = () => current !== null;

/** Calls `listener(true)` when a reading starts and `listener(false)` when none is left. */
export function onReadingAloud(listener: (speaking: boolean) => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/**
 * Reads `text` aloud, cutting off anything already being read.
 *
 * `onEnd` is called once, when this reading is over: finished, stopped, replaced or unable to play.
 * The returned function stops this reading. It does nothing if the reading is already over.
 * `rate` slows a reading down (1 is normal speed). `clips` are recorded sounds (URLs) played after
 * the words, in order (clips.ts): the reading, and so the app's quiet, ends after the last one.
 */
export function readAloud(
  text: string,
  onEnd?: () => void,
  { rate, clips = [] }: { rate?: number; clips?: string[] } = {},
): () => void {
  let over = false;
  let stopClips: (() => void) | null = null;
  const reading: Reading = {
    // The speech engine may report an old reading late; `over` makes that harmless.
    end: () => {
      if (over) return;
      over = true;
      clearTimeout(givingUp);
      stopClips?.();
      const quiet = current === reading;
      if (quiet) {
        current = null;
        tell(false);
      }
      onEnd?.();
      if (!quiet || current) return;
      for (const then of [...waiting]) {
        if (waiting.delete(then)) then();
      }
    },
  };
  const stop = () => {
    if (current !== reading) return;
    Speech.stop();
    reading.end();
  };
  const givingUp = setTimeout(stop, longestReadingMs(text, clips.length));
  // The words first, then the clips. A voice that fails still lets the clips play.
  const afterWords = () => {
    if (over || stopClips) return;
    if (clips.length === 0) return reading.end();
    stopClips = playClips(clips, reading.end);
  };

  // The new reading takes over before the old one ends, so nobody sees a quiet gap between them.
  const previous = current;
  current = reading;
  previous?.end(); // no longer current, so nobody hears "stopped speaking" in between
  tell(true);

  Speech.stop();
  Speech.speak(text, {
    language: 'en',
    ...(rate ? { rate } : {}),
    onDone: afterWords,
    onStopped: reading.end,
    onError: afterWords,
  });

  return stop;
}
