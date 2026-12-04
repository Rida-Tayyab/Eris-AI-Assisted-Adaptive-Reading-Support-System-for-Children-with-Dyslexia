// SCRUM-151: when the child sees a support. No DOM here; tested by session.test.mjs.
//
// The engine scores a support on the reading AFTER the one that triggered it
// (eris_intervention/session_bridge.py: recovery is whether the same error type appears
// again in the very next segment). So a support chosen after reading N is held, and shown
// with the next reading - sentence N+1, or in "Read it yourself" a retake of N, whichever
// comes first - and never drawn on the reading that triggered it:
//   - a word cue (delivery "transient") goes on that word wherever it appears in the next
//     reading. syllable_highlight, morpheme_highlight and letter_anchoring also go on every
//     other word in the next reading they apply to (SPREAD below): every multi-syllable
//     word, or every word with a mirror-image letter (b, d, p, q). If none of those is in
//     the next reading, those cues go on the words that hold the sound the child got wrong
//     (the error's `expected` phone, matched against each word's phones from segments.json).
//     If still no word gets the cue, it is shown on its own just before that reading - never
//     dropped;
//   - a persistent support switches on from the next reading and stays on.
// A support chosen after the last reading has nothing to be shown with: undelivered().

import { hasConfusableLetter, isMultiSyllable } from "./display.js";

// Word cues spread over the whole next reading, and which words each one applies to.
const SPREAD = {
  syllable_highlight: isMultiSyllable,
  morpheme_highlight: isMultiSyllable,
  letter_anchoring: hasConfusableLetter,
};

export function spreadsOverReading(item) {
  return item.delivery !== "persistent" && item.intervention_id in SPREAD;
}

// The flow between readings: supports waiting for the next reading, and those switched on.
export function emptyFlow() {
  return { queue: [], persistent: [] };
}

// A word holds the sound when its phones (segments.json, the speech pipeline's own phones for
// that word) include it. Words without phones (eSpeak NG not installed) never match.
export function hasSound(token, sound) {
  return Array.isArray(token.phones) && token.phones.includes(sound);
}

// Words match whatever their case or surrounding punctuation ("RAN" is "ran").
export function sameWord(a, b) {
  const norm = (text) => (text ?? "").toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
  return norm(a) !== "" && norm(a) === norm(b);
}

// A reading is about to be shown: its supports are what was queued, and the queue is used up.
// Returns the new flow, the word cues by word_index (in reading order), and the cues to show
// on their own first. A word gets one cue: a cue on its own word wins over one spread onto
// it, and of two spread onto it, the first queued wins.
export function deliver(flow, segment) {
  const onOwnWord = new Map();
  const spread = new Map();
  const standalone = [];
  const persistent = [...flow.persistent];
  const words = segment.tokens.filter((token) => token.word_index !== null);
  for (const item of flow.queue) {
    if (item.delivery === "persistent") {
      if (!persistent.some((on) => on.intervention_id === item.intervention_id)) {
        persistent.push(item);
      }
      continue;
    }
    const applies = spreadsOverReading(item) ? SPREAD[item.intervention_id] : () => false;
    const own = words.filter((token) => sameWord(token.text, item.word));
    let others = words.filter((token) => !own.includes(token) && applies(token.text));
    if (!own.length && !others.length && spreadsOverReading(item) && item.sound) {
      others = words.filter((token) => hasSound(token, item.sound));
    }
    if (!own.length && !others.length) {
      standalone.push(item);
      continue;
    }
    own.forEach((token) => onOwnWord.set(token.word_index, item));
    others.forEach((token) => {
      if (!spread.has(token.word_index)) spread.set(token.word_index, item);
    });
  }
  // Stable sort: for a word in both maps, the own-word cue comes later and wins.
  const onWord = new Map([...spread, ...onOwnWord].sort(([a], [b]) => a - b));
  return { flow: { queue: [], persistent }, onWord, standalone };
}

// What one error is matched to: the support chosen for it, if any (same type and word).
function matchErrors(errors, interventions, errorWord) {
  const handled = new Map(); // error position -> intervention
  for (const item of interventions) {
    const n = errors.findIndex((e, i) => !handled.has(i)
      && e.type === item.error_type && errorWord(e) === item.word);
    if (n >= 0) handled.set(n, item);
  }
  return handled;
}

// A reading's result arrived: the cards to show about it, and the flow with its supports
// queued for the next reading (replacing the queue: a replayed result does not add twice).
//   coming_up - a support chosen now, for the next reading
//   quiet     - an error noticed with no support (reason from the API, or why not)
//   clean     - nothing noticed
export function afterReading(flow, segment, interventions, errorWord) {
  const errors = segment.candidate_errors;
  const handled = matchErrors(errors, interventions, errorWord);
  const cards = interventions.map((item) => {
    const n = [...handled].find(([, chosen]) => chosen === item)?.[0];
    return { kind: "coming_up", item, error: n === undefined ? null : errors[n] };
  });
  errors.forEach((error, n) => {
    if (handled.has(n)) return;
    const reason = segment.not_acted_on?.[n]
      ?? (interventions.length ? "the engine chose to support another error in this sentence first"
        : "no support was chosen this time");
    cards.push({ kind: "quiet", error, reason });
  });
  if (!errors.length) cards.push({ kind: "clean" });
  // Each queued support keeps the sound its error was about (a phonological error's expected
  // phone), so deliver() can find the words that hold it.
  const soundOf = (item) => {
    const n = [...handled].find(([, chosen]) => chosen === item)?.[0];
    const expected = n === undefined ? null : errors[n].expected;
    return typeof expected === "string" && expected ? expected : null;
  };
  const queue = interventions.map((item) => ({ ...item, sound: soundOf(item) }));
  return { flow: { ...flow, queue }, cards };
}

// Supports chosen after the last reading: queued, never shown (the engine closes them as
// session_ended when the session closes).
export function undelivered(flow) {
  return [...flow.queue];
}
