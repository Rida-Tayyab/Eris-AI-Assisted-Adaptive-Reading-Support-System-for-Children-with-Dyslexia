// node --test for the page's API client and drawing helpers (run by
// backend/tests/test_demo_web_page.py, so pytest and CI run it too).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  createSilenceDetector, createWordFollower, encodeWav, FOLLOW, lastWordHeard, rms, SAMPLE_RATE,
  SILENCE,
} from "./audio.js";
import { HANDS_FREE, handsFree, START } from "./handsfree.js";
import {
  chunkTokens, confusableIndexes, hasConfusableLetter, isMultiSyllable, splitForDisplay,
} from "./display.js";
import { ApiError, createClient, differsFromFreshRun, errorMessage } from "./session.js";
import {
  afterReading, deliver, emptyFlow, hasSound, sameWord, undelivered,
} from "./supports.js";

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

// --- when a take stops by itself (audio.js) -----------------------------------------------------

test("rms is the root mean square of a window", () => {
  assert.equal(rms(new Float32Array(0)), 0);
  assert.equal(rms(new Float32Array(8)), 0);
  assert.equal(rms([0.5, -0.5, 0.5, -0.5]), 0.5);
  assert.ok(Math.abs(rms([1, 0]) - Math.SQRT1_2) < 1e-12);
});

// Feeds one level per 50 ms window; returns the time (ms) the detector first says stop.
function stopsAt(levels) {
  const over = createSilenceDetector();
  const at = levels.findIndex((level, i) => over(level, i * SILENCE.windowMs));
  return at < 0 ? null : at * SILENCE.windowMs;
}
const run = (level, ms) => Array(ms / SILENCE.windowMs).fill(level);
const SPEECH = 0.1;
const QUIET = 0.001;

test("silence before the child starts reading never stops the take", () => {
  assert.equal(stopsAt(run(QUIET, 10000)), null);
});

test("speech, then a quiet second, stops the take", () => {
  // Speech for 0-950 ms; quiet from 1000 ms -> stops 1000 ms later.
  assert.equal(stopsAt([...run(SPEECH, 1000), ...run(QUIET, 2000)]), 2000);
});

test("a pause shorter than the quiet time does not stop it", () => {
  const levels = [...run(SPEECH, 1000), ...run(QUIET, 900), ...run(SPEECH, 500),
    ...run(QUIET, 1100)];
  assert.equal(stopsAt(levels), 1000 + 900 + 500 + 1000);
});

test("a click is not speech, and a fading voice is not quiet", () => {
  // One loud 50 ms window is under the speech time: still waiting for the child.
  assert.equal(stopsAt([QUIET, SPEECH, ...run(QUIET, 3000)]), null);
  // Between the two levels counts as neither speech nor quiet: no stop while it lasts.
  const between = (SILENCE.speechLevel + SILENCE.quietLevel) / 2;
  assert.equal(stopsAt([...run(SPEECH, 1000), ...run(between, 3000)]), null);
});

test("the last word stops the take, matched like the page's other words", () => {
  const words = ["The", "cat", "ran", "fast."];
  assert.equal(lastWordHeard("the cat ran", words), false);
  assert.equal(lastWordHeard("the cat ran FAST", words), true);
  assert.equal(lastWordHeard("the cat ran fast!", words), true);
  assert.equal(lastWordHeard("the cat ran faster", words), false);
  assert.equal(lastWordHeard("", words), false);
  assert.equal(lastWordHeard(undefined, words), false);
  assert.equal(lastWordHeard("anything", []), false);
  assert.equal(lastWordHeard("anything", ["."]), false);
});

test("a last word the sentence says twice has to be heard twice", () => {
  const words = ["The", "dog", "saw", "the", "dog."];
  assert.equal(lastWordHeard("the dog saw", words), false);
  assert.equal(lastWordHeard("the dog saw the dog", words), true);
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
  // A syllable cue on "the": both "The" and "the" (0, 4), and "after" (3) - see below.
  const twice = deliver({ queue: [syllables("the")], persistent: [] }, S03);
  assert.deepEqual([...twice.onWord.keys()], [0, 3, 4]);
});

test("a syllable, word-part or letter cue spreads over the whole next reading", () => {
  // s3's syllable cue on "cat": s6 "The rat went under a mat." has no "cat", and "under"
  // is its one multi-syllable word.
  const { next } = readThenPresent(emptyFlow(), S03, [syllables("cat")], S06);
  assert.deepEqual([...next.onWord.keys()], [3]);
  assert.deepEqual(next.standalone, []);
  // Word parts: same words as syllables.
  const parts = deliver({ queue: [support("morpheme_highlight", "cat")], persistent: [] }, S06);
  assert.deepEqual([...parts.onWord.keys()], [3]);
  // Letter marks: every word with b, d, p or q - "under" (d) only in s6.
  const letters = deliver({ queue: [support("letter_anchoring", "But", "visual_reversal")],
    persistent: [] }, S06);
  assert.deepEqual([...letters.onWord.keys()], [3]);
  // A cue that is not one of these three still goes on its own word only.
  const sound = deliver({ queue: [soundCue("cat")], persistent: [] }, S06);
  assert.equal(sound.onWord.size, 0);
  assert.deepEqual(sound.standalone.map((item) => item.intervention_id), ["phoneme_audio_cue"]);
});

test("a second multi-syllable word in the same next reading also gets the cue", () => {
  const S = sentence(20, "The rabbit played in the garden.");
  const next = deliver({ queue: [syllables("rabbit")], persistent: [] }, S);
  assert.deepEqual([...next.onWord.keys()], [1, 5]); // "rabbit" and "garden"; not "played"
  assert.equal(next.onWord.get(5).intervention_id, "syllable_highlight");
  assert.deepEqual(next.standalone, []);
});

test("a cue on its own word wins over one spread onto it", () => {
  // Letter marks spread onto "under" (d); a sound cue queued for "under" keeps it.
  const next = deliver({ queue: [support("letter_anchoring", "bed", "visual_reversal"),
    soundCue("under")], persistent: [] }, S06);
  assert.equal(next.onWord.get(3).intervention_id, "phoneme_audio_cue");
});

test("the multi-syllable and mirror-letter word tests", () => {
  for (const word of ["after", "under", "faster", "garden", "little", "wanted", "boxes"]) {
    assert.equal(isMultiSyllable(word), true, word);
  }
  for (const word of ["the", "cat", "fast", "time", "played", "makes", "RAN.", "", null]) {
    assert.equal(isMultiSyllable(word), false, String(word));
  }
  assert.equal(hasConfusableLetter("Bed"), true);
  assert.equal(hasConfusableLetter("quick"), true);
  assert.equal(hasConfusableLetter("cat"), false);
  assert.equal(hasConfusableLetter(null), false);
});

test("words match whatever their case or punctuation", () => {
  assert.equal(sameWord("RAN", "ran"), true);
  assert.equal(sameWord("rat.", "Rat"), true);
  assert.equal(sameWord("fast", "faster"), false);
  assert.equal(sameWord("", ""), false);
  assert.deepEqual([...deliver({ queue: [syllables("ran")], persistent: [] }, S02)
    .onWord.keys()], [6]); // "RAN."
});

test("a word cue with no word in the next reading to go on is shown on its own first", () => {
  // s4's syllable cue on "fast": s5 says "faster", not "fast" - but "faster" is a
  // multi-syllable word, so the cue spreads onto it instead of being shown alone.
  const { next } = readThenPresent(emptyFlow(), S04, [syllables("fast")], S05);
  assert.deepEqual([...next.onWord.keys()], [4]);
  assert.deepEqual(next.standalone, []);
  // s2's syllable cue on "rat": s4 "The cat ran fast." has no "rat" and no multi-syllable
  // word -> shown on its own before s4.
  const alone = readThenPresent(emptyFlow(), S02, [syllables("rat")], S04).next;
  assert.deepEqual(alone.standalone.map((item) => item.word), ["rat"]);
  assert.equal(alone.onWord.size, 0);
  // s3's sound cue on "rat": s4 has no "rat" -> played on its own before s4.
  const sound = readThenPresent(emptyFlow(), S03, [soundCue("rat")], S04).next;
  assert.deepEqual(sound.standalone.map((item) => item.intervention_id), ["phoneme_audio_cue"]);
});

test("a word cue with no word is still shown, never dropped", () => {
  // Spread onto "faster" in s5; on its own before s4, which has nothing to spread onto.
  const spread = deliver({ queue: [syllables(null)], persistent: [] }, S05);
  assert.deepEqual([...spread.onWord.keys()], [4]);
  assert.deepEqual(spread.standalone, []);
  const alone = deliver({ queue: [syllables(null)], persistent: [] }, S04);
  assert.equal(alone.standalone.length, 1);
  assert.equal(alone.onWord.size, 0);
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
  // On "mat" (5), and spread onto "under" (3).
  const { next } = readThenPresent(emptyFlow(), S06, [syllables("mat")], S06);
  assert.deepEqual([...next.onWord.keys()], [3, 5]);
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

// --- a word cue with nothing to spread to goes on the words with the same sound -------------
// Phones are what segments.json carries: the speech pipeline's own (eSpeak NG, refined), as
// eris/phone_branch.py makes them. Values below are its real output for these words.
const PHONES = {
  the: ["ð", "ə"], rat: ["r", "æ", "t"], hid: ["h", "ɪ", "d"], cat: ["k", "æ", "t"],
  ran: ["r", "æ", "n"], after: ["æ", "f", "t", "ɚ"], fast: ["f", "æ", "s", "t"],
};
const withPhones = (segment) => ({ ...segment, tokens: segment.tokens.map((token) => (
  token.word_index === null ? token : { ...token, phones: PHONES[token.text.toLowerCase()] ?? null })) });
const S08 = withPhones(sentence(8, "The rat hid."));
const slipOn = (word, expected) => ({ type: "phonological_substitution", word, word_index: 0,
  expected, observed: "d", reliability: "medium" });
// The queue after a reading whose error on `word` was about `expected`.
const queuedFor = (word, expected, item = syllables(word)) => afterReading(emptyFlow(),
  { ...S07, candidate_errors: [slipOn(word, expected)], not_acted_on: [null] }, [item],
  errorWord).flow;
const S07 = sentence(7, "The cat jumped over it and MISSED!");

test("a queued cue keeps the sound its error was about", () => {
  assert.equal(queuedFor("cat", "t").queue[0].sound, "t");
  const noSound = afterReading(emptyFlow(), { ...S07, candidate_errors: [
    { type: "omission", word: "cat", word_index: 1, reliability: "medium" }],
  not_acted_on: [null] }, [support("syllable_highlight", "cat", "omission")], errorWord);
  assert.equal(noSound.flow.queue[0].sound, null);
});

test("with no long word in the next sentence, the cue goes on the words with that sound", () => {
  // Sentence 8 "The rat hid." has no multi-syllable word; a /t/ slip on "cat" puts the cue on
  // "rat" (r æ t) - not on "The" (ð ə, a 't' only in its spelling), nor "hid" (h ɪ d).
  const next = deliver(queuedFor("cat", "t"), S08);
  assert.deepEqual([...next.onWord.keys()], [1]);
  assert.deepEqual(next.standalone, []);
  assert.equal(hasSound(S08.tokens[0], "t"), false);
});

test("words with the sound are only the fallback: long words still come first", () => {
  // Sentence 3 has "after": the cue goes there (and the misread word, if present), not on
  // every /t/ word.
  const next = deliver(queuedFor("mat", "t"), withPhones(S03));
  assert.deepEqual([...next.onWord.keys()], [3]);
});

test("no word with the sound, or words without phones: the cue is shown on its own", () => {
  assert.equal(deliver(queuedFor("cat", "z"), S08).standalone.length, 1);
  assert.equal(deliver(queuedFor("cat", "t"), sentence(8, "The rat hid.")).standalone.length, 1);
});

test("the sound fallback is for the visual cues only; a sound cue still plays on its own", () => {
  const next = deliver(queuedFor("cat", "t", soundCue("cat")), S08);
  assert.equal(next.onWord.size, 0);
  assert.equal(next.standalone.length, 1);
});

// --- the moving highlight follows the reader's voice ----------------------------------------

// Mic levels, one per 50 ms window: "s" speech, "q" quiet, "m" in between (neither).
function follow(pattern, wordCount = 5, windowMs = 50) {
  const update = createWordFollower(wordCount);
  const level = { s: SILENCE.speechLevel * 2, q: 0, m: (SILENCE.speechLevel + SILENCE.quietLevel) / 2 };
  return [...pattern].map((ch, i) => update(level[ch], i * windowMs));
}

test("the highlight starts on the first word and moves one word per new burst of voice", () => {
  const gap = "q".repeat(Math.ceil(FOLLOW.gapMs / 50) + 1);
  const seen = follow(`qq${"sss" + gap}${"ss" + gap}${"ssss" + gap}s`);
  assert.equal(seen[0], 0); // before the child starts
  assert.deepEqual([...new Set(seen)], [0, 1, 2, 3]);
});

test("a short dip inside a word does not move it, a long pause holds it", () => {
  assert.deepEqual([...new Set(follow("sssqsss"))], [0]); // 50 ms dip < gapMs
  const paused = follow(`ss${"q".repeat(40)}`); // two seconds of quiet after one word
  assert.equal(paused.at(-1), 0);
  assert.equal(follow(`ss${"q".repeat(40)}ss`).at(-1), 1); // and the next burst is one step
});

test("in-between levels neither start nor end a word, and it never passes the last word", () => {
  assert.deepEqual([...new Set(follow("ssmmmmmmss"))], [0]);
  const gap = "q".repeat(Math.ceil(FOLLOW.gapMs / 50) + 1);
  assert.equal(follow(`s${gap}`.repeat(10), 3).at(-1), 2);
});

// --- hands-free reading aloud ----------------------------------------------------------------

function drive(events, isLast = false) {
  let state = START;
  const log = [];
  for (const event of events) {
    const step = handsFree(state, typeof event === "string" ? { type: event } : event, { isLast });
    state = step.state;
    log.push(step.effects);
  }
  return { state, log };
}

test("a sentence is listened to, sent and shown, then the next follows with no button", () => {
  const { state, log } = drive(["presented", "take-ended", { type: "sent", ok: true },
    "result-shown"]);
  assert.deepEqual(log, [["listen"], ["send"], ["wait"], ["next"]]);
  assert.equal(state.phase, "presenting");
  assert.deepEqual(drive(["presented", "take-ended", { type: "sent", ok: true },
    "result-shown"], true).log.at(-1), ["finish"]); // after the last sentence: the summary
});

test("silence brings a prompt and a fresh take, never an empty send", () => {
  const { state, log } = drive(["presented", "silence", "silence"]);
  assert.deepEqual(log.slice(1), [["prompt", "restart"], ["prompt", "restart"]]);
  assert.equal(state.phase, "listening");
});

test("a reading the models could not analyse is listened to again; other failures stop", () => {
  const retried = drive(["presented", "take-ended", { type: "sent", ok: false, retry: true }]);
  assert.deepEqual(retried.log.at(-1), ["prompt", "listen"]);
  assert.equal(retried.state.phase, "listening");
  const failed = drive(["presented", "take-ended", { type: "sent", ok: false, retry: false }]);
  assert.deepEqual(failed.log.at(-1), ["stop"]);
});

test("Read again listens to the same sentence, and the old result timer then does nothing", () => {
  const { state, log } = drive(["presented", "take-ended", { type: "sent", ok: true },
    "read-again", "result-shown"]);
  assert.deepEqual(log.slice(3), [["retake"], []]);
  assert.equal(state.phase, "listening");
});

test("events that do not fit the moment are ignored", () => {
  for (const [events, phase] of [
    [["take-ended"], "presenting"], // nothing is being listened to yet
    [["presented", "read-again"], "listening"], // no result on screen
    [["presented", "result-shown"], "listening"],
  ]) {
    const { state, log } = drive(events);
    assert.deepEqual(log.at(-1), []);
    assert.equal(state.phase, phase);
  }
});

test("the hands-free pauses are page timings", () => {
  assert.deepEqual(HANDS_FREE, { resultMs: 3000, silenceMs: 15000 });
});