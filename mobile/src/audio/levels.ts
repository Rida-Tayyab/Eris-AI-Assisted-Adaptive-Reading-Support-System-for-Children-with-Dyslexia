// The mic level, measured on the device: when a sentence is over, and which word the reader is
// on. None of this reaches the speech models and none of it judges the reading.
//
// The quiet that ends a sentence comes from assessment_config.json (reading_speech.end_silence_s):
// it has to outlast a hesitation (asr.hesitation_onset_ms), or a pause to work out a word would
// end the recording instead of being heard as part of it. The rest are capture and display
// settings (what counts as voice, where the highlight sits), not decision thresholds, so they live
// here. All are estimates until tried with children's voices.
import { END_SILENCE_S } from '../api/limits';

/**
 * Levels are the RMS of the mic signal (floats in [-1, 1]) over one window of `windowMs`.
 * Speech has to reach `speechLevel` for `speechMs` in all (one click or bump is not reading),
 * then stay below `quietLevel` for `quietMs`. Two levels, so a voice fading out is not taken for
 * speech starting again.
 */
export const SILENCE = {
  windowMs: 50,
  speechLevel: 0.03,
  quietLevel: 0.015,
  speechMs: 250,
  quietMs: END_SILENCE_S * 1000,
};

/** The highlight moves on when the voice starts again after a gap of at least `gapMs`. */
export const FOLLOW = { gapMs: 120 };

export function rms(samples: ArrayLike<number>): number {
  if (!samples.length) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i += 1) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/** Has the window's level reached speech? */
export const isSpeech = (level: number) => level >= SILENCE.speechLevel;

/**
 * Feed it one window's level at a time, with its time in ms. It returns true once the sentence is
 * over: speech was heard, and it has been quiet for `quietMs` since.
 */
export function createSilenceDetector(options: Partial<typeof SILENCE> = {}) {
  const { speechLevel, quietLevel, speechMs, quietMs } = { ...SILENCE, ...options };
  let lastAt: number | null = null;
  let speech = 0; // ms of speech-level windows so far
  let quietSince: number | null = null;
  return function update(level: number, atMs: number): boolean {
    const elapsed = lastAt === null ? 0 : atMs - lastAt;
    lastAt = atMs;
    if (level >= speechLevel) speech += elapsed;
    if (level >= quietLevel) {
      quietSince = null;
      return false;
    }
    if (quietSince === null) quietSince = atMs;
    return speech >= speechMs && atMs - quietSince >= quietMs;
  };
}

/**
 * Following the reader: each time the voice starts again after a gap, the reader is taken to be on
 * the next word. Approximate by nature: words run together are one step, a pause holds the
 * highlight, and it never goes past the last word. Returns the 0-based index among `wordCount`.
 */
export function createWordFollower(
  wordCount: number,
  options: Partial<typeof SILENCE & typeof FOLLOW> = {},
) {
  const { speechLevel, quietLevel, gapMs } = { ...SILENCE, ...FOLLOW, ...options };
  const last = Math.max(0, wordCount - 1);
  let index = 0;
  let started = false;
  let inWord = false;
  let quietSince: number | null = null;
  return function update(level: number, atMs: number): number {
    if (level >= speechLevel) {
      if (!inWord) {
        if (started) index = Math.min(index + 1, last);
        started = true;
        inWord = true;
      }
      quietSince = null;
    } else if (level < quietLevel) {
      if (quietSince === null) quietSince = atMs;
      if (inWord && atMs - quietSince >= gapMs) inWord = false;
    }
    return index;
  };
}
