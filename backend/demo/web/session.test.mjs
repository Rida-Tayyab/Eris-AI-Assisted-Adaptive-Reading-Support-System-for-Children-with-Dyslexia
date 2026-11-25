// node --test for the page's API client and drawing helpers (run by
// backend/tests/test_demo_web_page.py, so pytest and CI run it too).
import assert from "node:assert/strict";
import { test } from "node:test";

import { encodeWav, SAMPLE_RATE } from "./audio.js";
import { chunkTokens, confusableIndexes, splitForDisplay } from "./display.js";
import { ApiError, createClient, differsFromFreshRun, errorMessage } from "./session.js";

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
