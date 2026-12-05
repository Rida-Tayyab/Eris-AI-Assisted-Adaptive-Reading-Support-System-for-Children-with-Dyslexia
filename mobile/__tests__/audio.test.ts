// The recorder: WAV encoding, the pause that ends a take, the word the voice is on, and the web
// recorder itself against stand-ins for the browser's audio objects.
import { asr, reading_speech } from '../../backend/assessment_config.json';
import { createSilenceDetector, createWordFollower, rms, SILENCE } from '../src/audio/levels';
import { startRecording as startOnPhone } from '../src/audio/recorder';
import { startRecording } from '../src/audio/recorder.web';
import { MicUnavailable } from '../src/audio/types';
import { encodeWav, SAMPLE_RATE, toBase64 } from '../src/audio/wav';

describe('encodeWav', () => {
  const header = (bytes: Uint8Array) => {
    const view = new DataView(bytes.buffer);
    const text = (at: number) => String.fromCharCode(...bytes.slice(at, at + 4));
    return {
      riff: text(0),
      size: view.getUint32(4, true),
      wave: text(8),
      fmt: text(12),
      pcm: view.getUint16(20, true),
      channels: view.getUint16(22, true),
      rate: view.getUint32(24, true),
      byteRate: view.getUint32(28, true),
      bits: view.getUint16(34, true),
      data: text(36),
      dataSize: view.getUint32(40, true),
    };
  };

  test('writes a 16 kHz mono 16-bit PCM header, as the backend checks it', () => {
    const bytes = encodeWav(new Float32Array(10));

    expect(bytes.length).toBe(44 + 20);
    expect(header(bytes)).toEqual({
      riff: 'RIFF',
      size: 36 + 20,
      wave: 'WAVE',
      fmt: 'fmt ',
      pcm: 1,
      channels: 1,
      rate: SAMPLE_RATE,
      byteRate: SAMPLE_RATE * 2,
      bits: 16,
      data: 'data',
      dataSize: 20,
    });
  });

  test('turns samples into 16-bit values, clamped to [-1, 1]', () => {
    const view = new DataView(encodeWav([0, 1, -1, 0.5, 2, -3]).buffer);
    const samples = [0, 1, 2, 3, 4, 5].map((i) => view.getInt16(44 + i * 2, true));

    expect(samples).toEqual([0, 32767, -32768, 16383, 32767, -32768]);
  });
});

test.each([[[]], [[1]], [[1, 2]], [[1, 2, 3]], [[0, 255, 128, 7, 64]]])(
  'toBase64(%j) is standard base64',
  (values) => {
    const bytes = Uint8Array.from(values);
    expect(toBase64(bytes)).toBe(Buffer.from(bytes).toString('base64'));
  },
);

test('rms is the level of a window', () => {
  expect(rms([])).toBe(0);
  expect(rms([0.5, -0.5])).toBeCloseTo(0.5);
});

describe('the pause that ends a take', () => {
  /** Feeds one level per window; returns the time (ms) the detector said "over", or null. */
  function run(levels: number[]) {
    const over = createSilenceDetector();
    for (let n = 0; n < levels.length; n += 1) {
      if (over(levels[n], n * SILENCE.windowMs)) return n * SILENCE.windowMs;
    }
    return null;
  }
  const windows = (ms: number, level: number) => Array(ms / SILENCE.windowMs).fill(level);
  const SPEECH = 0.1;
  const QUIET = 0;
  const BETWEEN = (SILENCE.speechLevel + SILENCE.quietLevel) / 2;

  test('speech, then the closing quiet from the config: the take is over', () => {
    const at = run([...windows(500, SPEECH), ...windows(SILENCE.quietMs + 500, QUIET)]);

    expect(SILENCE.quietMs).toBe(reading_speech.end_silence_s * 1000);
    expect(at).toBe(500 + SILENCE.quietMs);
  });

  test('a hesitation on a hard word does not end the sentence: the rest is still heard', () => {
    // A pause just past the point where it counts as a hesitation, then the reading goes on.
    const hesitation = asr.hesitation_onset_ms + 500;
    const levels = [...windows(500, SPEECH), ...windows(hesitation, QUIET), ...windows(500, SPEECH)];

    expect(run(levels)).toBeNull();
  });

  test('silence alone never ends a take: there is nothing to send', () => {
    expect(run(windows(5000, QUIET))).toBeNull();
  });

  test('a click is not reading', () => {
    expect(run([...windows(100, SPEECH), ...windows(3000, QUIET)])).toBeNull();
  });

  test('a short pause between words does not end it', () => {
    expect(run([...windows(500, SPEECH), ...windows(800, QUIET), ...windows(500, SPEECH)])).toBeNull();
  });

  test('a voice fading out (between the two levels) is not yet quiet', () => {
    expect(run([...windows(500, SPEECH), ...windows(3000, BETWEEN)])).toBeNull();
  });
});

describe('the word the voice is on', () => {
  const SPEECH = 0.1;

  test('moves on each time the voice starts again after a gap, never past the last word', () => {
    const follow = createWordFollower(3);
    const seen: number[] = [];
    let t = 0;
    const feed = (level: number, ms: number) => {
      for (let end = t + ms; t < end; t += 50) seen.push(follow(level, t));
    };
    feed(0, 200); // before reading: the first word
    feed(SPEECH, 200); // word 1
    feed(0, 200);
    feed(SPEECH, 200); // word 2
    feed(0, 200);
    feed(SPEECH, 200); // word 3
    feed(0, 200);
    feed(SPEECH, 200); // more speech: stays on the last word

    expect(Math.max(...seen)).toBe(2);
    expect(seen.slice(0, 8).every((i) => i === 0)).toBe(true);
    expect(seen.at(-1)).toBe(2);
  });

  test('a gap shorter than gapMs keeps the same word', () => {
    const follow = createWordFollower(5);
    follow(SPEECH, 0);
    follow(0, 50); // 50 ms: too short to be between words
    expect(follow(SPEECH, 100)).toBe(0);
  });
});

test('on a phone there is no recorder yet: starting says so', async () => {
  await expect(startOnPhone()).rejects.toBeInstanceOf(MicUnavailable);
});

// --- the web recorder, against stand-ins for the browser -----------------------------------------

describe('the web recorder', () => {
  const g = globalThis as Record<string, unknown>;
  let level = 0;
  let clock = 0;
  const stopTrack = jest.fn();

  class FakeMediaRecorder {
    mimeType = 'audio/webm';
    private listeners: Record<string, ((event: unknown) => void)[]> = {};
    addEventListener(type: string, listener: (event: unknown) => void) {
      (this.listeners[type] ??= []).push(listener);
    }
    start() {}
    stop() {
      this.listeners.dataavailable?.forEach((f) => f({ data: new Blob(['audio']) }));
      this.listeners.stop?.forEach((f) => f({}));
    }
  }

  class FakeAudioContext {
    createAnalyser() {
      return {
        fftSize: 0,
        getFloatTimeDomainData: (frame: Float32Array) => frame.fill(level),
      };
    }
    createMediaStreamSource() {
      return { connect() {} };
    }
    async decodeAudioData() {
      return { duration: 0.5 };
    }
    async close() {}
  }

  class FakeOfflineAudioContext {
    constructor(
      readonly channels: number,
      readonly length: number,
      readonly rate: number,
    ) {}
    createBufferSource() {
      return { buffer: null, connect() {}, start() {} };
    }
    async startRendering() {
      return { getChannelData: () => new Float32Array(this.length).fill(0.25) };
    }
  }

  const saved: Record<string, unknown> = {};
  beforeEach(() => {
    jest.useFakeTimers();
    level = 0;
    clock = 0;
    stopTrack.mockReset();
    for (const name of ['MediaRecorder', 'AudioContext', 'OfflineAudioContext', 'navigator']) {
      saved[name] = g[name];
    }
    g.MediaRecorder = FakeMediaRecorder;
    g.AudioContext = FakeAudioContext;
    g.OfflineAudioContext = FakeOfflineAudioContext;
    Object.defineProperty(globalThis, 'navigator', {
      configurable: true,
      value: {
        mediaDevices: {
          getUserMedia: jest.fn(async () => ({ getTracks: () => [{ stop: stopTrack }] })),
        },
      },
    });
    jest.spyOn(performance, 'now').mockImplementation(() => clock);
  });

  afterEach(() => {
    jest.useRealTimers();
    jest.restoreAllMocks();
    for (const [name, value] of Object.entries(saved)) {
      Object.defineProperty(globalThis, name, { configurable: true, writable: true, value });
    }
  });

  /** Lets `ms` of windows go by at the current level. */
  const pass = (ms: number) => {
    for (let t = 0; t < ms; t += SILENCE.windowMs) {
      clock += SILENCE.windowMs;
      jest.advanceTimersByTime(SILENCE.windowMs);
    }
  };

  test('reports the level, ends by itself after the pause, and gives a 16 kHz WAV', async () => {
    const onLevel = jest.fn();
    const onAutoStop = jest.fn();
    const take = await startRecording({ onLevel, onAutoStop });

    level = 0.1;
    pass(500);
    expect(onLevel).toHaveBeenLastCalledWith(expect.closeTo(0.1, 5), clock);
    expect(onAutoStop).not.toHaveBeenCalled();
    level = 0;
    pass(SILENCE.quietMs + 100);
    expect(onAutoStop).toHaveBeenCalledTimes(1);

    const wav = Buffer.from(await take.stop(), 'base64');
    expect(wav.subarray(0, 4).toString()).toBe('RIFF');
    expect(wav.readUInt16LE(22)).toBe(1); // mono
    expect(wav.readUInt32LE(24)).toBe(16000);
    expect(wav.readUInt32LE(40)).toBe(0.5 * 16000 * 2); // 0.5 s of 16-bit samples
    expect(stopTrack).toHaveBeenCalled(); // the microphone is released
    expect(await take.stop()).toBe(wav.toString('base64')); // the same WAV every time
  });

  test('cancel throws the take away and releases the microphone', async () => {
    const onLevel = jest.fn();
    const take = await startRecording({ onLevel });

    take.cancel();
    pass(200);

    expect(stopTrack).toHaveBeenCalled();
    expect(onLevel).not.toHaveBeenCalled();
    expect(await take.stop()).toBe('');
  });

  test('a refused or missing microphone is MicUnavailable', async () => {
    const nav = globalThis.navigator as unknown as {
      mediaDevices: { getUserMedia: jest.Mock } | undefined;
    };
    nav.mediaDevices!.getUserMedia.mockRejectedValueOnce(new Error('NotAllowedError'));
    await expect(startRecording()).rejects.toBeInstanceOf(MicUnavailable);

    nav.mediaDevices = undefined;
    await expect(startRecording()).rejects.toBeInstanceOf(MicUnavailable);
  });
});
