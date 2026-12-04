// SCRUM-149: record one sentence from the mic and turn it into what the speech models take:
// a 16 kHz mono 16-bit PCM WAV. The conversion happens here, in the browser, so the server
// needs no audio decoder. The audio only lives in memory until it is posted.

import { sameWord } from "./supports.js";

export const SAMPLE_RATE = 16000;

// Float samples in [-1, 1] -> a 16-bit PCM WAV file (ArrayBuffer). Pure; tested under node.
export function encodeWav(samples, sampleRate = SAMPLE_RATE) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  const text = (offset, value) => [...value].forEach((ch, i) => view.setUint8(offset + i, ch.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true); // fmt chunk size
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, i) => {
    const clamped = Math.max(-1, Math.min(1, sample));
    view.setInt16(44 + i * 2, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  });
  return buffer;
}

// Whatever the browser recorded (webm/ogg, any rate, any channels) -> 16 kHz mono samples.
async function toMono16k(blob) {
  const context = new AudioContext();
  try {
    const decoded = await context.decodeAudioData(await blob.arrayBuffer());
    const length = Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE));
    const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
    const source = offline.createBufferSource();
    source.buffer = decoded;
    source.connect(offline.destination);
    source.start();
    const rendered = await offline.startRendering();
    return rendered.getChannelData(0);
  } finally {
    await context.close();
  }
}

// --- when to stop listening (capture only: none of this reaches the speech models) ----------

// Silence auto-stop: levels are the RMS of the mic signal (floats in [-1, 1]) over one
// short window. Speech has to reach SPEECH_LEVEL for SPEECH_MS in all (so a single click or
// bump does not count as the child starting to read), then stay below QUIET_LEVEL for
// QUIET_MS. Two levels, so a voice fading out is not mistaken for speech starting again.
// These are capture settings - when the mic stops listening - NOT decision thresholds for
// judging a child's reading, so they deliberately live here and not in
// assessment_config.json (CLAUDE.md's rule covers assessment decisions only). Do not move
// them there. They are untested estimates until tried with a real child's voice.
export const SILENCE = { windowMs: 50, speechLevel: 0.03, quietLevel: 0.015, speechMs: 250,
  quietMs: 1000 };

export function rms(samples) {
  if (!samples.length) return 0;
  let sum = 0;
  for (const sample of samples) sum += sample * sample;
  return Math.sqrt(sum / samples.length);
}

// Feed it one window's level at a time (with its time in ms); it returns true once the
// reading is over: speech was heard, and it has been quiet for quietMs since.
export function createSilenceDetector(options = {}) {
  const { speechLevel, quietLevel, speechMs, quietMs } = { ...SILENCE, ...options };
  let lastAt = null;
  let speech = 0; // ms of speech-level windows so far
  let quietSince = null;
  return function update(level, atMs) {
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

// Following the reader: the moving highlight sits on the word the child is reading. Each
// time the voice starts again after a gap of at least gapMs (below quietLevel), the reader
// is taken to be on the next word. Same mic level as the silence auto-stop, measured in the
// browser; nothing leaves the device. Approximate by nature: words run together are one
// step, a pause holds the highlight, and it never goes past the last word. A capture/display
// setting like SILENCE, not an assessment threshold.
export const FOLLOW = { gapMs: 120 };

// Feed it one window's level at a time (with its time in ms); it returns the index (0-based)
// of the word to highlight, among wordCount words.
export function createWordFollower(wordCount, options = {}) {
  const { speechLevel, quietLevel, gapMs } = { ...SILENCE, ...FOLLOW, ...options };
  const last = Math.max(0, wordCount - 1);
  let index = 0;
  let started = false;
  let inWord = false;
  let quietSince = null;
  return function update(level, atMs) {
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

// Last-word auto-stop: true once the browser's recognizer has heard the sentence's last
// word - as many times as the sentence says it, so "the dog saw the dog" does not stop at
// the first "dog". Words are matched like the page's other word matching (sameWord).
export function lastWordHeard(transcript, sentenceWords) {
  const words = sentenceWords.filter((word) => sameWord(word, word));
  if (!words.length) return false;
  const last = words[words.length - 1];
  const needed = words.filter((word) => sameWord(word, last)).length;
  const heard = (transcript ?? "").split(/\s+/).filter((word) => sameWord(word, last)).length;
  return heard >= needed;
}

// The browser's own speech recognizer, if it has one (Chrome: webkitSpeechRecognition).
export function speechRecognizer() {
  return globalThis.SpeechRecognition ?? globalThis.webkitSpeechRecognition ?? null;
}

// Watches the mic level and calls trigger() when the silence detector says the reading is
// over; every window's level also goes to onLevel(level, atMs). Returns a function that
// stops watching.
function watchSilence(stream, trigger, onLevel = () => {}) {
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  analyser.fftSize = 2048;
  context.createMediaStreamSource(stream).connect(analyser);
  const frame = new Float32Array(analyser.fftSize);
  const over = createSilenceDetector();
  const timer = setInterval(() => {
    analyser.getFloatTimeDomainData(frame);
    const level = rms(frame);
    const at = performance.now();
    onLevel(level, at);
    if (over(level, at)) trigger();
  }, SILENCE.windowMs);
  return () => {
    clearInterval(timer);
    context.close();
  };
}

// Listens with the browser's recognizer purely to see the last word go by, then calls
// trigger(). What it hears is thrown away: never shown, sent or scored. Returns a function
// that stops it, or null when the browser has no recognizer.
// NOT APPROVED FOR USE WITH REAL CHILDREN WITHOUT GUARDIAN CONSENT - INTERNAL DEV/DEBUG TOOL ONLY. The
// browser's recognizer may send the child's voice to the browser maker's speech service
// (Chrome: Google). Off by default (the #last-word checkbox); keep it off for any session
// with a real child, committee presentation included, until there is a consent flow for this.
function watchLastWord(sentenceWords, trigger) {
  const Recognizer = speechRecognizer();
  if (!Recognizer || !sentenceWords.length) return null;
  try {
    const recognizer = new Recognizer();
    recognizer.continuous = true;
    recognizer.interimResults = true;
    recognizer.lang = "en-US";
    recognizer.onresult = (event) => {
      const transcript = Array.from(event.results, (result) => result[0].transcript).join(" ");
      if (lastWordHeard(transcript, sentenceWords)) trigger();
    };
    recognizer.onerror = () => {}; // silence and the button still stop the take
    recognizer.start();
    return () => {
      recognizer.onresult = null;
      recognizer.abort();
    };
  } catch {
    return null;
  }
}

// start() begins recording; stop() resolves to the WAV. One recorder per sentence take.
// The operator's stop button calls stop(). It also stops by itself - after a silence once
// the child has read something, or, with lastWord on, when the sentence's last word is
// heard - and then calls onAutoStop(), which should stop it the same way the button does.
// onLevel(level, atMs) gets the mic level of every window while it records (the page uses
// it to follow the reader and to notice the child has started). stop() can be called more
// than once; every call gets the same WAV. cancel() ends the take and throws it away.
export async function startRecording({ sentenceWords = [], lastWord = false,
  onAutoStop = () => {}, onLevel = () => {} } = {}) {
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new Error("this browser cannot record from a microphone");
  }
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  const recorder = new MediaRecorder(stream);
  const chunks = [];
  recorder.addEventListener("dataavailable", (event) => chunks.push(event.data));
  const stopped = new Promise((resolve) => recorder.addEventListener("stop", resolve));
  recorder.start();

  let triggered = false;
  const trigger = () => {
    if (triggered) return;
    triggered = true;
    onAutoStop();
  };
  const unwatch = [watchSilence(stream, trigger, onLevel)];
  if (lastWord) unwatch.push(watchLastWord(sentenceWords, trigger));

  let wav = null;
  return {
    cancel() {
      if (wav) return;
      triggered = true;
      wav = Promise.resolve(null);
      unwatch.forEach((fn) => fn?.());
      recorder.stop();
      stream.getTracks().forEach((track) => track.stop()); // release the mic
    },
    stop() {
      if (wav) return wav;
      triggered = true; // stopped: no auto-stop after this
      unwatch.forEach((fn) => fn?.());
      wav = (async () => {
        recorder.stop();
        await stopped;
        stream.getTracks().forEach((track) => track.stop()); // release the mic
        const samples = await toMono16k(new Blob(chunks, { type: recorder.mimeType }));
        return encodeWav(samples);
      })();
      return wav;
    },
  };
}
