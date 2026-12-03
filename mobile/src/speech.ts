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

/**
 * Reads `text` aloud, cutting off anything already being read.
 *
 * `onEnd` is called once, when this reading is over: finished, stopped, replaced or unable to play.
 * The returned function stops this reading. It does nothing if the reading is already over.
 */
export function readAloud(text: string, onEnd?: () => void): () => void {
  current?.end();

  let over = false;
  const reading: Reading = {
    // The speech engine may report an old reading late; `over` makes that harmless.
    end: () => {
      if (over) return;
      over = true;
      if (current === reading) current = null;
      onEnd?.();
    },
  };
  current = reading;

  Speech.stop();
  Speech.speak(text, {
    language: 'en',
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
