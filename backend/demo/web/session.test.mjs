// node --test for the page's API client and drawing helpers (run by
// backend/tests/test_demo_web_page.py, so pytest and CI run it too).
import assert from "node:assert/strict";
import { test } from "node:test";

import { encodeWav, SAMPLE_RATE } from "./audio.js";
import { chunkTokens, confusableIndexes, splitForDisplay } from "./display.js";
import { ApiError, createClient, differsFromFreshRun, errorMessage } from "./session.js";
import { afterReading, deliver, emptyFlow, sameWord, undelivered } from "./supports.js";

// A fake fetch that answers from a queue and records every call.
function fakeFetch(answers) {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body) });
    const [status, body] = answers.shift();
    return { status, json: async () => body };
  };
  return { calls, fetchImpl };
}

const started = (id, source = "assessment") =>
  [201, { reading_session_id: id, learner_state_source: source }];

test("a fresh start makes one call and matches the clean demo run", async () => {
  const { calls, fetchImpl } = fakeFetch([started(1)]);
  const result = await createClient(fetchImpl).startSession(7);
  assert.deepEqual(calls, [{ url: "/reading-sessions", body: { child_id: 7 } }]);
  assert.deepEqual(result.staleClosed, []);
  assert.equal(differsFromFreshRun(result), false);
});

test("a session left open is closed through the API, then the start is retried", async () => {
  const { calls, fetchImpl } = fakeFetch([
    [409, { detail: { code: "session_in_progress", reading_session_id: 4 } }],
    [200, { reading_session_id: 4, status: "closed" }],
    started(5, "saved"),
  ]);
  const result = await createClient(fetchImpl).startSession(7);
  assert.deepEqual(calls.map((c) => c.url),
    ["/reading-sessions", "/reading-sessions/4/close", "/reading-sessions"]);
  assert.deepEqual(result.staleClosed, [4]);
  assert.equal(result.session.reading_session_id, 5);
  assert.equal(differsFromFreshRun(result), true);
});

test("a learner loaded from saved state is flagged even with nothing stale", async () => {
  const { fetchImpl } = fakeFetch([started(2, "saved")]);
  assert.equal(differsFromFreshRun(await createClient(fetchImpl).startSession(7)), true);
});

test("other refusals are not retried and nothing is closed", async () => {
  const { calls, fetchImpl } = fakeFetch([[409, { detail: { code: "assessment_required" } }]]);
  await assert.rejects(createClient(fetchImpl).startSession(7), ApiError);
  assert.equal(calls.length, 1);
});

test("a segment is sent exactly as segments.json gives it", async () => {
  const { calls, fetchImpl } = fakeFetch([[200, { interventions: [] }]]);
  const segment = {
    segment_id: "PASS_001-s06", sentence: "ignored", tokens: [], not_acted_on: [null],
    candidate_errors: [{ type: "phonological_substitution", word: "mat", word_index: 5 }],
  };
  await createClient(fetchImpl).submitSegment(3, segment);
  assert.deepEqual(calls, [{
    url: "/reading-sessions/3/segments",
    body: { segment_id: "PASS_001-s06", candidate_errors: segment.candidate_errors },
  }]);
});

test("a failed segment or close raises instead of looking like success", async () => {
  const { fetchImpl } = fakeFetch([[409, { detail: { code: "session_not_in_progress" } }]]);
  await assert.rejects(createClient(fetchImpl).submitSegment(3, { segment_id: "s" }), ApiError);
});

test("the word split is a display device: onset + rest, or between vowel groups", () => {
  assert.deepEqual(splitForDisplay("mat"), ["m", "at"]);
  assert.deepEqual(splitForDisplay("fast"), ["f", "ast"]);
  assert.deepEqual(splitForDisplay("But"), ["B", "ut"]);
  assert.deepEqual(splitForDisplay("dustbin"), ["dust", "bin"]);
  assert.deepEqual(splitForDisplay("a"), ["a"]);
  assert.equal(splitForDisplay("searched").join(""), "searched");
});

test("confusable letters and text chunks", () => {
  assert.deepEqual(confusableIndexes("But"), [0]);
  assert.deepEqual(confusableIndexes("dustbin"), [0, 4]);
  const tokens = ["The", " ", "cat", " ", "ran", " ", "fast", "."].map((text, i) =>
    ({ text, word_index: /\w/.test(text) ? i / 2 : null }));
  assert.deepEqual(chunkTokens(tokens).map((c) => c.map((t) => t.text).join("")),
    ["The cat ran ", "fast."]);
});

// --- SCRUM-149: "Read it yourself" -------------------------------------------------------------

test("a take is posted as WAV with only the sentence's segment id, never its text", async () => {
  const calls = [];
  const fetchImpl = async (url, init) => {
    calls.push({ url, init });
    return { status: 200, json: async () => ({ segment: { interventions: [] } }) };
  };
  const wav = encodeWav(new Float32Array(160));
  await createClient(fetchImpl).listen(3, "PASS_001-s06", 2, wav);
  assert.equal(calls.length, 1);
  const url = new URL(calls[0].url, "http://x");
  assert.equal(url.pathname, "/demo/listen");
  assert.deepEqual(Object.fromEntries(url.searchParams),
    { reading_session_id: "3", segment_id: "PASS_001-s06", take: "2" });
  assert.equal(calls[0].init.method, "POST");
  assert.equal(calls[0].init.headers["Content-Type"], "audio/wav");
  assert.equal(calls[0].init.body, wav);
});

test("a refused take raises with the API's own message", async () => {
  const fetchImpl = async () => ({ status: 503, json: async () => ({
    detail: { code: "asr_unavailable", message: "The speech models are not reachable" } }) });
  const error = await createClient(fetchImpl).listen(3, "PASS_001-s01", 1, new ArrayBuffer(0))
    .catch((e) => e);
  assert.ok(error instanceof ApiError);
  assert.equal(error.status, 503);
  assert.equal(errorMessage(error), "The speech models are not reachable");
});

test("encodeWav writes a 16 kHz mono 16-bit PCM WAV the worker accepts", () => {
  const samples = new Float32Array([0, 0.5, -0.5, 1, -1, 2, -2]);
  const view = new DataView(encodeWav(samples));
  const text = (at, n) => String.fromCharCode(...Array.from({ length: n }, (_, i) => view.getUint8(at + i)));
  assert.equal(text(0, 4), "RIFF");
  assert.equal(text(8, 4), "WAVE");
  assert.equal(view.getUint32(4, true), 36 + samples.length * 2);
  assert.equal(view.getUint16(20, true), 1); // PCM
  assert.equal(view.getUint16(22, true), 1); // mono
  assert.equal(view.getUint32(24, true), SAMPLE_RATE);
  assert.equal(SAMPLE_RATE, 16000);
  assert.equal(view.getUint16(34, true), 16);
  assert.equal(view.getUint32(40, true), samples.length * 2);
  const pcm = Array.from(samples, (_, i) => view.getInt16(44 + i * 2, true));
  assert.deepEqual(pcm, [0, 16383, -16384, 32767, -32768, 32767, -32768]); // clamped
});


// --- SCRUM-151: a support is shown with the next reading, never on the one that triggered it -
// PASS_001's own sentences, and interventions shaped as the API returns them.

const sentence = (number, text) => ({
  number, segment_id: `PASS_001-s${String(number).padStart(2, "0")}`, sentence: text,
  tokens: (() => {
    let index = 0;
    return text.match(/[A-Za-z']+|[^A-Za-z']+/g).map((part) => ({
      text: part, word_index: /[A-Za-z]/.test(part) ? index++ : null }));
  })(),
});
const S02 = sentence(2, "The rat saw the cat and RAN.");
const S03 = sentence(3, "The cat ran after the rat.");
const S04 = sentence(4, "The cat ran fast.");
const S05 = sentence(5, "But the rat ran faster.");
const S06 = sentence(6, "The rat went under a mat.");
const S15 = sentence(15, "No rat.");

const support = (intervention_id, word, error_type = "phonological_substitution",
  delivery = "transient") => ({ error_type, intervention_id, word, label: intervention_id,
  modality: "visual_cue", delivery });
const soundCue = (word) => support("phoneme_audio_cue", word);
const syllables = (word) => support("syllable_highlight", word);
const spacing = support("spacing", "But", "visual_reversal", "persistent");
const slip = (word, word_index) => ({ type: "phonological_substitution", word, word_index,
  reliability: "medium" });
const errorWord = (error) => error.word ?? error.heard;

// One reading's result, then the next reading presented: what the page does between them.
function readThenPresent(flow, read, interventions, next) {
  const after = afterReading(flow, { ...read, candidate_errors: interventions.map(
    (item, i) => slip(item.word, i)), not_acted_on: interventions.map(() => null) },
  interventions, errorWord);
  return { after, next: deliver(after.flow, next) };
}

test("a word cue goes on that word in the next reading, every time it appears", () => {
  // s2's cue on "rat": s3 is "The cat ran after the rat." -> on "rat" (word 5) only.
  const { next } = readThenPresent(emptyFlow(), S02, [soundCue("rat")], S03);
  assert.deepEqual([...next.onWord.keys()], [5]);
  assert.equal(next.onWord.get(5).intervention_id, "phoneme_audio_cue");
  assert.deepEqual(next.standalone, []);
  const twice = deliver({ queue: [syllables("the")], persistent: [] }, S03);
  assert.deepEqual([...twice.onWord.keys()], [0, 4]); // "The" ... "the"
});

test("words match whatever their case or punctuation", () => {
  assert.equal(sameWord("RAN", "ran"), true);
  assert.equal(sameWord("rat.", "Rat"), true);
  assert.equal(sameWord("fast", "faster"), false);
  assert.equal(sameWord("", ""), false);
  assert.deepEqual([...deliver({ queue: [syllables("ran")], persistent: [] }, S02)
    .onWord.keys()], [6]); // "RAN."
});

test("a word cue whose word is not in the next reading is shown on its own first", () => {
  // s4's cue on "fast": s5 says "faster", not "fast".
  const { next } = readThenPresent(emptyFlow(), S04, [syllables("fast")], S05);
  assert.deepEqual(next.standalone.map((item) => item.word), ["fast"]);
  assert.equal(next.onWord.size, 0); // never spread over the next sentence's words
  // s3's sound cue on "rat": s4 has no "rat" -> played on its own before s4.
  const sound = readThenPresent(emptyFlow(), S03, [soundCue("rat")], S04).next;
  assert.deepEqual(sound.standalone.map((item) => item.intervention_id), ["phoneme_audio_cue"]);
});

test("a word cue with no word is still shown on its own, never dropped", () => {
  const next = deliver({ queue: [syllables(null)], persistent: [] }, S05);
  assert.equal(next.standalone.length, 1);
  assert.equal(next.onWord.size, 0);
});

test("nothing new is drawn on the reading that triggered it", () => {
  const after = afterReading(emptyFlow(), { ...S06, candidate_errors: [slip("mat", 5)],
    not_acted_on: [null] }, [syllables("mat")], errorWord);
  assert.deepEqual(after.cards.map((card) => card.kind), ["coming_up"]);
  assert.equal(after.cards[0].error.word, "mat");
  assert.deepEqual(after.flow.queue.map((item) => item.word), ["mat"]); // held, not drawn
  assert.deepEqual(after.flow.persistent, []);
});

test("a persistent support switches on from the next reading and stays on", () => {
  const after = afterReading(emptyFlow(), { ...S05, candidate_errors: [
    { type: "visual_reversal", word: "But", word_index: 0, reliability: "medium" }],
  not_acted_on: [null] }, [spacing], errorWord);
  assert.deepEqual(after.flow.persistent, []); // not on the sentence that triggered it
  const s06 = deliver(after.flow, S06);
  assert.deepEqual(s06.flow.persistent.map((item) => item.intervention_id), ["spacing"]);
  assert.deepEqual(s06.standalone, []);
  assert.equal(s06.onWord.size, 0);
  const s07 = deliver(afterReading(s06.flow, { ...S06, candidate_errors: [],
    not_acted_on: [] }, [], errorWord).flow, S03);
  assert.deepEqual(s07.flow.persistent.map((item) => item.intervention_id), ["spacing"]);
  // Chosen again while already on: still one, never switched on twice.
  assert.equal(deliver({ ...s07.flow, queue: [spacing] }, S04).flow.persistent.length, 1);
});

test("a clean reading queues nothing and the next reading is plain", () => {
  const after = afterReading(emptyFlow(), { ...S03, candidate_errors: [], not_acted_on: [] },
    [], errorWord);
  assert.deepEqual(after.cards, [{ kind: "clean" }]);
  const next = deliver(after.flow, S04);
  assert.equal(next.onWord.size + next.standalone.length + next.flow.persistent.length, 0);
});

test("a queued support is shown once, with the very next reading only", () => {
  const { next } = readThenPresent(emptyFlow(), S02, [soundCue("rat")], S03);
  assert.deepEqual(next.flow.queue, []); // used up
  const afterThat = deliver(next.flow, S06); // s6 also has "rat"
  assert.equal(afterThat.onWord.size, 0);
});

test("a retake is the next reading: it gets what the last take queued", () => {
  // "Read it yourself": take 1 of s6 queues a cue; take 2 of s6 is shown with it.
  const { next } = readThenPresent(emptyFlow(), S06, [syllables("mat")], S06);
  assert.deepEqual([...next.onWord.keys()], [5]);
});

test("a replayed result replaces the queue instead of adding to it", () => {
  const read = { ...S06, candidate_errors: [slip("mat", 5)], not_acted_on: [null] };
  const once = afterReading(emptyFlow(), read, [syllables("mat")], errorWord);
  const replayed = afterReading(once.flow, read, [syllables("mat")], errorWord);
  assert.equal(replayed.flow.queue.length, 1);
});

test("a support chosen after the last sentence is reported as not shown", () => {
  const after = afterReading(emptyFlow(), { ...S15, candidate_errors: [
    { type: "omission", word: "No", word_index: 0, reliability: "medium" }],
  not_acted_on: [null] }, [support("syllable_highlight", "No", "omission")], errorWord);
  assert.deepEqual(undelivered(after.flow).map((item) => item.word), ["No"]);
  assert.deepEqual(undelivered(emptyFlow()), []);
});

test("errors with no support still get a card saying why", () => {
  const after = afterReading(emptyFlow(), { ...S06, candidate_errors: [slip("mat", 5),
    { type: "hesitation", word: "went", word_index: 2, reliability: "medium" }],
  not_acted_on: [null, "interventions for this type are currently paused"] },
  [syllables("mat")], errorWord);
  assert.deepEqual(after.cards.map((card) => card.kind), ["coming_up", "quiet"]);
  assert.equal(after.cards[1].reason, "interventions for this type are currently paused");
});