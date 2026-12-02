// SCRUM-151: when the child sees a support. No DOM here; tested by session.test.mjs.
//
// The engine scores a support on the reading AFTER the one that triggered it
// (eris_intervention/session_bridge.py: recovery is whether the same error type appears
// again in the very next segment). So a support chosen after reading N is held, and shown
// with the next reading - sentence N+1, or in "Read it yourself" a retake of N, whichever
// comes first - and never drawn on the reading that triggered it:
//   - a word cue (delivery "transient") goes on that word wherever it appears in the next
//     reading; if the word is not there, it is shown on its own just before that reading.
//     It is never spread over the whole sentence, and never dropped;
//   - a persistent support switches on from the next reading and stays on.
// A support chosen after the last reading has nothing to be shown with: undelivered().

// The flow between readings: supports waiting for the next reading, and those switched on.
export function emptyFlow() {
  return { queue: [], persistent: [] };
}

// Words match whatever their case or surrounding punctuation ("RAN" is "ran").
export function sameWord(a, b) {
  const norm = (text) => (text ?? "").toLowerCase().replace(/[^\p{L}\p{N}']/gu, "");
  return norm(a) !== "" && norm(a) === norm(b);
}

// A reading is about to be shown: its supports are what was queued, and the queue is used up.
// Returns the new flow, the word cues by word_index, and the cues to show on their own first.
export function deliver(flow, segment) {
  const onWord = new Map();
  const standalone = [];
  const persistent = [...flow.persistent];
  for (const item of flow.queue) {
    if (item.delivery === "persistent") {
      if (!persistent.some((on) => on.intervention_id === item.intervention_id)) {
        persistent.push(item);
      }
      continue;
    }
    const at = segment.tokens
      .filter((token) => token.word_index !== null && sameWord(token.text, item.word))
      .map((token) => token.word_index);
    if (at.length) at.forEach((index) => onWord.set(index, item));
    else standalone.push(item);
  }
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
  return { flow: { ...flow, queue: interventions.map((item) => ({ ...item })) }, cards };
}

// Supports chosen after the last reading: queued, never shown (the engine closes them as
// session_ended when the session closes).
export function undelivered(flow) {
  return [...flow.queue];
}
