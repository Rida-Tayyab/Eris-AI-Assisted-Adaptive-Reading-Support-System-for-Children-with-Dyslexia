// Recorded sound clips (1A: "mmm", "aah", "nnn"), played one after another in the browser. The
// app's voice cannot say a sound on its own, so these are recordings the backend serves.
// Only src/speech.ts plays them, as part of a reading, so the microphone stays closed meanwhile.

/** This platform can play clips. */
export const canPlayClips = true;

/** Quiet time before each clip, so the sounds come one at a time and not as one noise. */
export const CLIP_GAP_MS = 500;

/**
 * Plays `urls` in order, each after CLIP_GAP_MS of quiet, then calls `onEnd` once. A clip that
 * cannot be loaded or played is passed over, so a missing file never leaves the child waiting.
 * The returned function stops the clips without calling `onEnd`.
 */
export function playClips(urls: string[], onEnd: () => void): () => void {
  let stopped = false;
  let audio: HTMLAudioElement | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const stop = () => {
    stopped = true;
    clearTimeout(timer);
    audio?.pause();
  };
  const playAfterGap = (index: number) => {
    timer = setTimeout(() => {
      if (stopped) return;
      if (index >= urls.length) {
        stop();
        onEnd();
        return;
      }
      const clip = new Audio(urls[index]);
      audio = clip;
      let moved = false;
      const next = () => {
        if (moved || stopped) return; // "ended" and a late "error" must not both move on
        moved = true;
        playAfterGap(index + 1);
      };
      clip.onended = next;
      clip.onerror = next;
      clip.play().catch(next);
    }, index >= urls.length ? 0 : CLIP_GAP_MS);
  };

  playAfterGap(0);
  return stop;
}
