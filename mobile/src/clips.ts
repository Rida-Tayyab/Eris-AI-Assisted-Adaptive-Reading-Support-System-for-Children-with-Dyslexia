// Recorded sound clips on the phone apps: not played yet (only the web app is tested so far, see
// clips.web.ts). With canPlayClips false the item screens read the prompt's tts_text instead.

export const canPlayClips = false;

export const CLIP_GAP_MS = 500;

/** Plays nothing: ends at once. */
export function playClips(_urls: string[], onEnd: () => void): () => void {
  onEnd();
  return () => {};
}
