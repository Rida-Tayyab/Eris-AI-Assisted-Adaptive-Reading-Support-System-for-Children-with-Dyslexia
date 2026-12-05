// The recorder on Expo web: the browser microphone, turned into what the speech models take (a
// 16 kHz mono 16-bit WAV) here in the browser, so the server needs no audio decoder. The audio
// lives in memory only, until it is sent; nothing is stored on the device.
import { createSilenceDetector, rms, SILENCE } from './levels';
import { MicUnavailable, type RecorderOptions, type Recording } from './types';
import { encodeWav, SAMPLE_RATE, toBase64 } from './wav';

export { MicUnavailable, type RecorderOptions, type Recording } from './types';

/** Whatever the browser recorded (webm/ogg, any rate, any channels) -> 16 kHz mono samples. */
async function toMono16k(blob: Blob): Promise<Float32Array> {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const length = Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE));
    const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    return (await offline.startRendering()).getChannelData(0);
  } finally {
    await context.close();
  }
}

/** Every window: the level goes to onLevel, and the silence detector may end the take. */
function watchLevel(stream: MediaStream, onLevel: (level: number, atMs: number) => void) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  context.createMediaStreamSource(stream).connect(analyser);
  const frame = new Float32Array(analyser.fftSize);
  const timer = setInterval(() => {
    analyser.getFloatTimeDomainData(frame);
    onLevel(rms(frame), performance.now());
  }, SILENCE.windowMs);
  return () => {
    clearInterval(timer);
    void context.close();
  };
}

async function openMic(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
    throw new MicUnavailable('This browser cannot record from a microphone.');
  }
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
  } catch (error) {
    // Permission refused, or no microphone at all.
    throw new MicUnavailable(error instanceof Error ? error.message : String(error));
  }
}

/** One take. It ends by itself after the reader's pause (onAutoStop), or with stop()/cancel(). */
export async function startRecording({
  onLevel = () => {},
  onAutoStop = () => {},
}: RecorderOptions = {}): Promise<Recording> {
  const stream = await openMic();
  const recorder = new MediaRecorder(stream);
  const chunks: Blob[] = [];
  recorder.addEventListener('dataavailable', (event) => chunks.push(event.data));
  const stopped = new Promise((resolve) => recorder.addEventListener('stop', resolve));
  recorder.start();

  let ended = false; // stopped or cancelled: no auto-stop after this
  const over = createSilenceDetector();
  const unwatch = watchLevel(stream, (level, atMs) => {
    if (ended) return;
    onLevel(level, atMs);
    if (over(level, atMs)) {
      ended = true;
      onAutoStop();
    }
  });
  const release = () => stream.getTracks().forEach((track) => track.stop());

  let wav: Promise<string> | null = null;
  return {
    cancel() {
      if (wav) return;
      ended = true;
      wav = Promise.resolve('');
      unwatch();
      recorder.stop();
      release();
    },
    stop() {
      if (wav) return wav;
      ended = true;
      unwatch();
      wav = (async () => {
        recorder.stop();
        await stopped;
        release();
        const samples = await toMono16k(new Blob(chunks, { type: recorder.mimeType }));
        return toBase64(encodeWav(samples));
      })();
      return wav;
    },
  };
}
