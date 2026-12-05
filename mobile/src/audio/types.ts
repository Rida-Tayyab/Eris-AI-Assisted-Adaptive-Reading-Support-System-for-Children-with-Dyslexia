// What every recorder (recorder.ts, recorder.web.ts) takes and gives. In a file of its own: on
// the web, './recorder' is recorder.web.ts itself.

export type RecorderOptions = {
  /** Every window's mic level (RMS in [-1, 1]) and its time in ms, while the take records. */
  onLevel?: (level: number, atMs: number) => void;
  /** The take ended by itself: speech was heard, then a pause (audio/levels.ts). */
  onAutoStop?: () => void;
};

export type Recording = {
  /** Ends the take: base64 of a 16 kHz mono 16-bit WAV. Every call gets the same one. */
  stop: () => Promise<string>;
  /** Ends the take and throws it away; the microphone is released. */
  cancel: () => void;
};

export class MicUnavailable extends Error {
  constructor(message = 'No microphone can be used here.') {
    super(message);
    this.name = 'MicUnavailable';
  }
}
