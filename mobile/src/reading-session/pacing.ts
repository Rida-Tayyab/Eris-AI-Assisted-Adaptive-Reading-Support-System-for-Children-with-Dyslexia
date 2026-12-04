// How the reading screen is paced. Screen timings, not decisions: none of these changes what the
// backend records or chooses (DESIGN.md rule 6 is about thresholds that decide things, which
// stay in assessment_config.json). Carried over from the dev/debug tool's page.
export const PACING = {
  /** The kind words after a sentence stay this long before the next sentence. */
  afterReadingMs: 2000,
  /** No voice for this long after listening starts: a gentle prompt, and a fresh take. */
  silenceMs: 15000,
  /** "Word-by-word paced highlight": one word every this many ms. */
  pacedWordMs: 550,
};

/** Speaking rate of the sound cues (played when the word is tapped): slowed for the target sound,
 * near normal for the word. */
export const AUDIO_RATE: Record<string, number> = {
  phoneme_audio_cue: 0.5,
  pronunciation_playback: 0.9,
};

export const isAudioCue = (interventionId: string) => interventionId in AUDIO_RATE;
