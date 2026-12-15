// The browser clip player (1A sounds): in order, a gap before each, a bad clip passed over.
import { CLIP_GAP_MS, playClips } from '../src/clips.web';

type FakeClip = { url: string; onended?: () => void; onerror?: () => void; paused: boolean };
let clips: FakeClip[] = [];
let failPlay = new Set<string>();

class FakeAudio {
  url: string;
  onended?: () => void;
  onerror?: () => void;
  paused = false;
  constructor(url: string) {
    this.url = url;
    clips.push(this as unknown as FakeClip);
  }
  play() {
    return failPlay.has(this.url) ? Promise.reject(new Error('blocked')) : Promise.resolve();
  }
  pause() {
    this.paused = true;
  }
}

beforeEach(() => {
  jest.useFakeTimers();
  clips = [];
  failPlay = new Set();
  (globalThis as { Audio?: unknown }).Audio = FakeAudio;
});
afterEach(() => jest.useRealTimers());

const urls = () => clips.map((clip) => clip.url);

test('plays the clips in order, each after the gap, then ends once', async () => {
  const end = jest.fn();
  playClips(['m.wav', 'a.wav', 'n.wav'], end);

  expect(urls()).toEqual([]); // the gap comes first, after the instruction
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);
  expect(urls()).toEqual(['m.wav']);

  clips[0].onended!();
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS - 1);
  expect(urls()).toEqual(['m.wav']);
  await jest.advanceTimersByTimeAsync(1);
  expect(urls()).toEqual(['m.wav', 'a.wav']);

  clips[1].onended!();
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);
  clips[2].onended!();
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);

  expect(urls()).toEqual(['m.wav', 'a.wav', 'n.wav']);
  expect(end).toHaveBeenCalledTimes(1);
});

test('a clip that cannot load or play is passed over', async () => {
  const end = jest.fn();
  failPlay.add('a.wav');
  playClips(['m.wav', 'a.wav', 'n.wav'], end);

  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);
  clips[0].onerror!(); // m.wav did not load
  clips[0].onended?.(); // a late "ended" does not move on twice
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS); // a.wav: play() refused
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);
  clips[2].onended!();
  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);

  expect(urls()).toEqual(['m.wav', 'a.wav', 'n.wav']);
  expect(end).toHaveBeenCalledTimes(1);
});

test('stopping silences the clip and never calls onEnd', async () => {
  const end = jest.fn();
  const stop = playClips(['m.wav', 'a.wav'], end);

  await jest.advanceTimersByTimeAsync(CLIP_GAP_MS);
  stop();
  clips[0].onended?.();
  await jest.advanceTimersByTimeAsync(10 * CLIP_GAP_MS);

  expect(clips[0].paused).toBe(true);
  expect(urls()).toEqual(['m.wav']);
  expect(end).not.toHaveBeenCalled();
});
