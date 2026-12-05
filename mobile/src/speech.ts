import * as Speech from 'expo-speech';

// The app has one voice. All read-aloud goes through here, so that a new reading replaces the
// old one and a component can only stop the reading it started itself. expo-speech on its own
// queues readings, and its stop() silences whoever is speaking.

type Reading = { end: () => void };

let current: Reading | null = null;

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
 * `rate` slows a reading down (1 is normal speed).
 */
export function readAloud(
  text: string,
  onEnd?: () => void,
  { rate }: { rate?: number } = {},
): () => void {
  const replaced = current;
  let over = false;
  const reading: Reading = {
    // The speech engine may report an old reading late; `over` makes that harmless.
    end: () => {
      if (over) return;
      over = true;
      if (current === reading) {
        current = null;
        tell(false);
      }
      onEnd?.();
    },
  };
  current = reading;
  replaced?.end(); // no longer current, so nobody hears "stopped speaking" in between
  tell(true);

  Speech.stop();
  Speech.speak(text, {
    language: 'en',
    ...(rate ? { rate } : {}),
    onDone: reading.end,
    onStopped: reading.end,
    onError: reading.end,
  });

  return () => {
    if (current !== reading) return;
    Speech.stop();
    reading.end();
  };
}
