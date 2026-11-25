// node --test for the page's API client and drawing helpers (run by
// backend/tests/test_demo_web_page.py, so pytest and CI run it too).
import assert from "node:assert/strict";
import { test } from "node:test";

import { chunkTokens, confusableIndexes, splitForDisplay } from "./display.js";
import { ApiError, createClient, differsFromFreshRun } from "./session.js";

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
