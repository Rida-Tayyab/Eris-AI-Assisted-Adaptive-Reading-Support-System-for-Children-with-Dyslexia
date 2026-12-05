// SCRUM-147: internal dev/debug tool - the storybook reading screen (the app's own is
// mobile/src/reading-session/, SCRUM-186). Every step is a real call to the API
// (start -> one segment per sentence -> close); the scripted errors come from
// /demo/segments.json, built by the same build_segments() as the terminal run.
import {
  chunkTokens,
  confusableIndexes,
  errorIndex,
  ERROR_NAMES,
  errorWord,
  splitForDisplay,
} from "./display.js";
import { createWordFollower, SILENCE, speechRecognizer, startRecording } from "./audio.js";
import { HANDS_FREE, handsFree, START } from "./handsfree.js";
import { ApiError, createClient, differsFromFreshRun, errorMessage } from "./session.js";
import { afterReading, deliver, emptyFlow, spreadsOverReading, undelivered } from "./supports.js";

const $ = (id) => document.getElementById(id);
const LISTEN_MS = 700; // pacing for the "Listening..." moment; the call itself is real
// A word cue whose word is not in the next reading is shown on its own first (SCRUM-151):
// at least this long, and for a sound, until it has finished playing.
const CUE_MS = 2500;
const CUE_AUDIO_MAX_MS = 20000; // only if the browser never reports the end of playback
const MODALITY_ICON = { audio: "\u{1F50A}", visual_cue: "\u{1F50D}", text_layout: "\u{1F520}",
  pacing: "\u{23F1}\u{FE0F}" };
const PERSISTENT_LAYOUT = { spacing: "layout-spacing", font_size_increase: "layout-big",
  moving_word_highlight: "sweep" };

const client = createClient(fetch.bind(window));
let data;
let state;

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key === "onclick") node.addEventListener("click", value);
    else node.setAttribute(key, value);
  }
  for (const child of children) node.append(child);
  return node;
}

// Resolves when the word has been spoken (or at once, if the browser cannot speak).
function speak(text, rate) {
  if (!("speechSynthesis" in window)) return Promise.resolve();
  return new Promise((resolve) => {
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "en-US";
    utterance.rate = rate;
    utterance.onend = resolve;
    utterance.onerror = resolve;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  });
}

const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });
const AUDIO_RATE = { phoneme_audio_cue: 0.5, pronunciation_playback: 0.9 };

// --- the page's own illustration (SCRUM-145) -----------------------------------------------

function updateIllustration(segment) {
  const figure = $("page-illustration");
  if (!segment.image_file) {
    figure.hidden = true;
    return;
  }
  const img = $("page-illustration-img");
  // image_file is "images/PASS_.../page_NN.png", relative to passage_library/, which is
  // mounted at /demo/passage-library (sibling of /demo/static, not nested under it). The
  // page itself is served at /demo/ (trailing slash), so this resolves to that mount.
  img.src = `passage-library/${segment.image_file}`;
  img.alt = `Illustration for page ${segment.page_number} of "${data.passage.title}"`;
  $("page-illustration-caption").textContent = `Page ${segment.page_number}`;
  figure.hidden = false;
}

// --- the sentence ------------------------------------------------------------------------------

// autoplay: an audio cue speaks its word when drawn - not when a reading is redrawn to show
// its result, which would replay a cue the child already heard.
function renderWord(token, flagged, intervention, autoplay = true) {
  const word = el("span", { class: flagged ? "word flagged" : "word", "data-index": token.word_index });
  const id = intervention?.intervention_id;
  if (id === "syllable_highlight" || id === "morpheme_highlight") {
    if (id === "morpheme_highlight") word.classList.add("morph");
    splitForDisplay(token.text).forEach((part, i) => {
      if (i > 0 && id === "syllable_highlight") word.append(el("span", { class: "part-gap" }, "·"));
      word.append(el("span", { class: `part ${i % 2 ? "b" : "a"}` }, part));
    });
  } else if (id === "letter_anchoring") {
    const marked = new Set(confusableIndexes(token.text));
    [...token.text].forEach((ch, i) =>
      word.append(marked.has(i) ? el("span", { class: "anchor-letter" }, ch) : ch));
  } else {
    word.append(token.text);
  }
  if (id in AUDIO_RATE) {
    // Browser speech stands in for the app's audio: slowed for the target sound, normal
    // pace for the whole word.
    const rate = AUDIO_RATE[id];
    const button = el("button", { class: "speaker", title: intervention.label,
      onclick: () => speak(token.text, rate) }, "\u{1F50A}");
    word.append(button);
    if (autoplay) setTimeout(() => speak(token.text, rate), 250);
  }
  return word;
}

function persistentOn(id) {
  return state.flow.persistent.some((item) => item.intervention_id === id);
}

function renderSentence(segment, flagged = new Set(), onWord = new Map(), autoplay = true) {
  const sentence = $("sentence");
  clearInterval(state.pacer);
  sentence.replaceChildren();
  sentence.className = "sentence";
  for (const [id, cls] of Object.entries(PERSISTENT_LAYOUT)) {
    // Reading aloud, the moving highlight follows the child's voice instead (startListening).
    if (id === "moving_word_highlight" && state.mode === "mic") continue;
    if (persistentOn(id)) sentence.classList.add(cls);
  }
  const draw = (token) => (token.word_index === null
    ? document.createTextNode(token.text)
    : renderWord(token, flagged.has(token.word_index), onWord.get(token.word_index), autoplay));
  if (persistentOn("sentence_shortening")) {
    for (const chunk of chunkTokens(segment.tokens)) {
      sentence.append(el("span", { class: "chunk" }, ...chunk.map(draw)));
    }
  } else {
    sentence.append(...segment.tokens.map(draw));
  }
  if (persistentOn("paced_word_highlight")) {
    const words = [...sentence.querySelectorAll(".word")];
    let at = 0;
    state.pacer = setInterval(() => {
      words.forEach((w, i) => w.classList.toggle("paced", i === at));
      at = (at + 1) % (words.length + 2);
    }, 550);
  }
}

// --- what the API said ---------------------------------------------------------------------

function errorLine(error) {
  const heard = error.observed ? ` (heard "${error.observed}")` : "";
  return `${ERROR_NAMES[error.type] ?? error.type} on "${errorWord(error)}"${heard}`;
}

// A support chosen after this reading: shown with the next one (SCRUM-151), not on this one.
function comingUpCard(item, error) {
  const persistent = item.delivery === "persistent";
  const next = state.mode === "mic" ? "your next reading (this sentence again, or the next one)"
    : "the next sentence";
  const target = error ? errorLine(error) : `"${item.word}"`;
  return el("div", { class: "card support" },
    el("div", { class: "icon" }, MODALITY_ICON[item.modality] ?? "✨"),
    el("div", {},
      el("div", { class: "what" }, `Coming up: ${item.label}`),
      el("div", { class: "why" }, `Support for ${target} - `
        + (persistent ? `switches on from ${next} and stays on`
          : spreadsOverReading(item)
            ? `on that word and every word it applies to in ${next} (else on the words with `
              + "the same sound), or shown just before it"
            : `on that word in ${next}, or shown just before it`)),
      el("div", { class: "tags" },
        el("span", { class: "tag" }, `modality: ${item.modality}`),
        el("span", { class: "tag" }, `delivery: ${item.delivery}`),
        el("span", { class: "tag code" }, item.intervention_id),
        el("span", { class: "tag code" }, item.error_type))));
}

function quietCard(error, reason) {
  return el("div", { class: "card quiet" },
    el("div", { class: "icon" }, "\u{1F4DD}"),
    el("div", {},
      el("div", { class: "what" }, `Noticed ${errorLine(error)} - no support shown`),
      el("div", { class: "why" }, `Why: ${reason}.`),
      el("div", { class: "tags" },
        el("span", { class: "tag code" }, error.type),
        el("span", { class: "tag" }, `reliability: ${error.reliability}`))));
}

// A reading's result: the sentence as it was read (the supports it was shown with, plus the
// words flagged), and cards for what was noticed. Supports chosen now are queued, not drawn.
function showResult(segment, interventions) {
  const result = afterReading(state.flow, segment, interventions, errorWord);
  state.flow = result.flow;
  const flagged = new Set(segment.candidate_errors.map(errorIndex));
  renderSentence(segment, flagged, state.onWord, false);
  $("feedback").replaceChildren(...result.cards.map((card) => {
    if (card.kind === "coming_up") return comingUpCard(card.item, card.error);
    if (card.kind === "quiet") return quietCard(card.error, card.reason);
    return el("div", { class: "card clean" }, el("div", { class: "icon" }, "✔️"),
      el("div", {}, el("div", { class: "what" }, "Read smoothly - no support needed")));
  }));
  renderSupports();
}

function renderSupports() {
  const box = $("supports");
  box.hidden = state.flow.persistent.length === 0;
  box.replaceChildren("Supports switched on:",
    ...state.flow.persistent.map((item) => el("span", { class: "tag" }, item.label)));
}

// A word cue whose word is not in the coming reading, shown on its own just before it.
async function showStandalone(item) {
  const cue = $("cue");
  const word = item.word
    ? renderWord({ text: item.word, word_index: null }, false, item, false) : null;
  cue.replaceChildren(el("div", { class: "cue-label" }, `Before you read: ${item.label}`),
    ...(word ? [el("div", { class: "cue-word" }, word)] : []));
  cue.hidden = false;
  const shown = [wait(CUE_MS)];
  if (word && item.intervention_id in AUDIO_RATE) {
    // Never cut the sound off: stay until it has played (capped, should the browser never
    // report the end).
    shown.push(Promise.race([speak(item.word, AUDIO_RATE[item.intervention_id]),
      wait(CUE_AUDIO_MAX_MS)]));
  }
  await Promise.all(shown);
  cue.hidden = true;
}

// A reading is about to be shown: deliver what the last reading queued for it.
async function present(segment) {
  const delivered = deliver(state.flow, segment);
  state.flow = delivered.flow;
  state.onWord = delivered.onWord;
  const number = segment.number;
  for (const item of delivered.standalone) {
    state.log.push({ number, item, how: "shown just before it" });
    $("sentence").replaceChildren();
    await showStandalone(item);
  }
  for (const item of new Set(delivered.onWord.values())) {
    const on = segment.tokens.filter((token) => token.word_index !== null
      && delivered.onWord.get(token.word_index) === item).map((token) => `"${token.text}"`);
    state.log.push({ number, item, how: `on ${on.join(", ")}` });
  }
  for (const item of delivered.flow.persistent) {
    if (!state.log.some((entry) => entry.item.intervention_id === item.intervention_id
      && entry.how === "switched on")) state.log.push({ number, item, how: "switched on" });
  }
  renderSentence(segment, new Set(), delivered.onWord);
  renderSupports();
}

function renderProgress() {
  $("progress").replaceChildren(...data.segments.map((_, i) => el("span", {
    class: i < state.index ? "done" : i === state.index ? "current" : "",
  })));
}

// --- the flow ----------------------------------------------------------------------------------

function freshState(mode = "scripted") {
  // flow: supports queued for the next reading and those switched on (supports.js);
  // onWord: the word cues the current reading is shown with; log: where each was shown.
  // hf: where the hands-free reading is (handsfree.js); the timers are its silence prompt
  // and its pause on a result.
  return { session: null, index: -1, read: false, flow: emptyFlow(), onWord: new Map(),
    log: [], pacer: null, mode, take: 0, recorder: null, busy: false, hf: START,
    silenceTimer: null, resultTimer: null };
}

function chosenMode() {
  return document.querySelector('input[name="mode"]:checked')?.value ?? "scripted";
}

async function start() {
  state = freshState(chosenMode()); // the mode is fixed for the whole session
  $("summary").hidden = true;
  $("heard").hidden = true;
  const started = await client.startSession(data.child_id);
  state.session = started.session.reading_session_id;
  const notice = $("notice");
  notice.hidden = !differsFromFreshRun(started);
  if (!notice.hidden) {
    const closed = started.staleClosed.length
      ? `An unfinished session (#${started.staleClosed.join(", #")}) was closed first. ` : "";
    notice.replaceChildren(
      `${closed}This run continues from the learner's saved progress, so the supports chosen `
      + "can differ from a fresh reading session. For the fresh sequence, restart with ",
      el("code", {}, "python -m demo.reading_session --web"), ".");
  }
  const how = state.mode === "mic" ? "read aloud through the speech models" : "scripted errors";
  $("footer").textContent = `Live: reading session #${state.session} for child #${data.child_id}`
    + ` (${how}) - every step is a real call to the ERIS API.`;
  await nextSentence();
}

async function nextSentence() {
  state.index += 1;
  state.read = false;
  state.take = 0;
  const segment = data.segments[state.index];
  renderProgress();
  updateIllustration(segment); // SCRUM-145: this page's picture
  $("feedback").replaceChildren();
  $("heard").hidden = true;
  await present(segment); // SCRUM-151: any cue first, then the sentence with its supports
  if (state.mode === "scripted") await readCurrent();
  else await dispatch({ type: "presented" }); // hands-free: listen right away
}

async function readCurrent() {
  const segment = data.segments[state.index];
  $("listening").hidden = false;
  const [body] = await Promise.all([
    client.submitSegment(state.session, segment),
    new Promise((resolve) => { setTimeout(resolve, LISTEN_MS); }),
  ]);
  $("listening").hidden = true;
  state.read = true;
  showResult(segment, body.interventions);
}

// --- "Read it yourself", hands-free (handsfree.js) ------------------------------------------

// Feed one event to the hands-free flow and carry out what it says, in order. A failure stops
// hands-free reading with the error shown.
async function dispatch(event) {
  if (state.mode !== "mic") return;
  const step = handsFree(state.hf, event, { isLast: state.index === data.segments.length - 1 });
  state.hf = step.state;
  updateControls();
  try {
    for (const effect of step.effects) await EFFECTS[effect](event);
  } catch (error) {
    stopListening();
    state.hf = { phase: "stopped" };
    $("listening").hidden = true;
    $("error").textContent = `Something went wrong: ${errorMessage(error)}`;
    $("error").hidden = false;
    updateControls();
  }
}

function stopListening() {
  clearTimeout(state.silenceTimer);
  clearTimeout(state.resultTimer);
  state.recorder?.cancel();
  state.recorder = null;
  $("prompt").hidden = true;
}

// Open a take: the sentence is already on screen. The mic level drives the moving highlight
// (when it is on) and tells whether the child has started; the take ends by itself after the
// child's pause (audio.js), or on the last word with that option on.
async function startListening() {
  const segment = data.segments[state.index];
  const words = [...$("sentence").querySelectorAll(".word")];
  const follow = persistentOn("moving_word_highlight") ? createWordFollower(words.length) : null;
  let spoke = false;
  const recorder = await startRecording({
    sentenceWords: segment.tokens.filter((token) => token.word_index !== null)
      .map((token) => token.text),
    lastWord: !!speechRecognizer() && $("last-word").checked,
    onAutoStop: () => {
      if (state.recorder === recorder) dispatch({ type: "take-ended" });
    },
    onLevel: (level, at) => {
      if (state.recorder !== recorder) return;
      if (level >= SILENCE.speechLevel && !spoke) {
        spoke = true;
        $("prompt").hidden = true;
      }
      if (follow) {
        const current = follow(level, at);
        words.forEach((word, n) => word.classList.toggle("following", n === current));
      }
    },
  });
  state.recorder = recorder;
  $("listening").hidden = false;
  clearTimeout(state.silenceTimer);
  state.silenceTimer = setTimeout(() => {
    if (state.recorder === recorder && !spoke) dispatch({ type: "silence" });
  }, HANDS_FREE.silenceMs);
}

// The take is over: send it. A reading the models could not analyse submitted nothing, so it
// is listened to again; anything else that fails stops hands-free reading.
async function sendTake() {
  clearTimeout(state.silenceTimer);
  const recorder = state.recorder;
  state.recorder = null;
  $("prompt").hidden = true;
  $("sentence").querySelectorAll(".following").forEach((word) => word.classList.remove("following"));
  const wav = await recorder.stop();
  const segment = data.segments[state.index];
  state.take += 1;
  let result;
  try {
    result = await client.listen(state.session, segment.segment_id, state.take, wav);
  } catch (error) {
    $("listening").hidden = true;
    // 413/415/422: too long, unreadable, or not analysable - read it again.
    const retry = error instanceof ApiError && [413, 415, 422].includes(error.status);
    if (!retry) throw error;
    await dispatch({ type: "sent", ok: false, retry: true });
    return;
  }
  $("listening").hidden = true;
  state.read = true;
  // Rendered exactly like a scripted sentence, with what the models heard as its errors.
  showResult({ ...segment, candidate_errors: result.candidate_errors,
    not_acted_on: result.not_acted_on }, result.segment.interventions);
  $("heard").textContent = result.transcript
    ? `Heard: "${result.transcript}"` : "Heard: (no words recognised)";
  $("heard").hidden = false;
  await dispatch({ type: "sent", ok: true });
}

const EFFECTS = {
  listen: () => startListening(),
  prompt: () => { $("prompt").hidden = false; },
  restart: () => {
    state.recorder?.cancel();
    state.recorder = null;
    return startListening();
  },
  send: () => sendTake(),
  wait: () => {
    clearTimeout(state.resultTimer);
    state.resultTimer = setTimeout(() => dispatch({ type: "result-shown" }), HANDS_FREE.resultMs);
  },
  next: () => nextSentence(),
  finish: () => finish(),
  // A retake is the engine's next segment, so it is shown with what the last take queued.
  retake: async () => {
    clearTimeout(state.resultTimer);
    $("feedback").replaceChildren();
    $("heard").hidden = true;
    await present(data.segments[state.index]);
    await startListening();
  },
  stop: () => stopListening(),
};

function onReadAgain(event) {
  event.preventDefault();
  dispatch({ type: "read-again" });
}

async function finish() {
  clearInterval(state.pacer);
  stopListening();
  const closed = await client.close(state.session);
  const stat = (value, label) => el("div", { class: "stat" }, el("b", {}, String(value)),
    el("span", {}, label));
  const list = el("ol", {}, ...state.log.map(({ number, item, how }) =>
    el("li", {}, `Sentence ${number}: ${item.label} - ${how}`)));
  // Chosen after the last reading, so never shown (the engine closed them as session_ended).
  const left = undelivered(state.flow);
  const notShown = left.length ? el("p", { class: "why" }, "Chosen after the last sentence, "
    + "so not shown - there was no next sentence: "
    + left.map((item) => `${item.label}${item.word ? ` (for "${item.word}")` : ""}`).join("; ")
    + ".") : "";
  $("summary").replaceChildren(
    el("h2", {}, "Story finished"),
    el("div", { class: "stats" },
      stat(closed.segments, state.mode === "mic" ? "readings sent" : "sentences read"),
      // The engine's count of supports chosen; one chosen after the last sentence is never shown.
      stat(closed.interventions_shown, "supports chosen"),
      stat(closed.unresolved_counts.session_ended ?? 0, "still waiting at the end"),
      stat(closed.unresolved_counts.inconclusive ?? 0, "unclear outcome")),
    list,
    notShown,
    el("p", { class: "why" }, `Reading session #${closed.reading_session_id} is ${closed.status};`
      + " the learner's progress is saved for next time."));
  $("summary").hidden = false;
  state.index = data.segments.length;
  renderProgress();
}

function inStory() {
  return state && state.index >= 0 && state.index < data.segments.length;
}

function updateControls() {
  const next = $("next");
  const mic = state?.mode === "mic";
  if (!inStory()) next.textContent = state?.index >= 0 ? "Read again" : "Start reading";
  else if (!state.read) next.textContent = "Try again";
  else if (state.index === data.segments.length - 1) next.textContent = "Finish reading";
  else next.textContent = "Next sentence →";
  next.disabled = state.busy;
  // Reading aloud is hands-free (handsfree.js): after "Start reading", no button until the
  // story ends; only "Read again" while a reading's result is on screen.
  next.hidden = mic && inStory();
  $("retake").hidden = !(mic && inStory() && state.hf.phase === "result");

  // Opt-in, and only where the browser has a speech recognizer; fixed while a take records.
  const micChosen = mic || (!inStory() && chosenMode() === "mic");
  $("last-word-option").hidden = !micChosen || !speechRecognizer();
  $("last-word").disabled = !!state.recorder;

  // The mode can only change between sessions.
  for (const input of document.querySelectorAll('input[name="mode"]')) {
    input.disabled = inStory() || (input.value === "mic" && !data.mic_available);
  }
}

async function run(action) {
  $("error").hidden = true;
  state.busy = true;
  updateControls();
  try {
    await action();
  } catch (error) {
    $("listening").hidden = true;
    $("error").textContent = `Something went wrong: ${errorMessage(error)}`;
    $("error").hidden = false;
  } finally {
    state.busy = false;
    updateControls();
  }
}

function onNext() {
  if (state.busy) return undefined;
  return run(async () => {
    if (!inStory()) await start();
    else if (!state.read) await readCurrent(); // scripted retry: the API replays it
    else if (state.index === data.segments.length - 1) await finish();
    else await nextSentence();
  });
}


async function init() {
  const response = await fetch("segments.json");
  const body = await response.json();
  if (!response.ok) {
    $("error").textContent = body.detail?.message ?? `segments.json -> ${response.status}`;
    $("error").hidden = false;
    return;
  }
  data = body;
  state = freshState();
  $("title").textContent = data.passage.title;
  $("level").textContent = data.passage.level.replace(/_/g, " ");
  document.title = `ERIS - ${data.passage.title}`;
  $("mic-note").textContent = data.mic_available ? ""
    : "(start the reading session with --web --mic to use the microphone)";
  renderProgress();
  $("next").addEventListener("click", onNext);
  $("retake").addEventListener("click", onReadAgain);
  for (const input of document.querySelectorAll('input[name="mode"]')) {
    input.addEventListener("change", updateControls);
  }
  updateControls();
}

init();
