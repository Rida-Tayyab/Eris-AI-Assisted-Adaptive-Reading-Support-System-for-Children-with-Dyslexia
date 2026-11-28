// SCRUM-147: the storybook reading screen. Every step is a real call to the API
// (start -> one segment per sentence -> close); the scripted errors come from
// /demo/segments.json, built by the same build_segments() as the terminal demo.
import {
  chunkTokens,
  confusableIndexes,
  errorIndex,
  ERROR_NAMES,
  errorWord,
  splitForDisplay,
} from "./display.js";
import { startRecording } from "./audio.js";
import { createClient, differsFromFreshRun, errorMessage } from "./session.js";

const $ = (id) => document.getElementById(id);
const LISTEN_MS = 700; // pacing for the "Listening..." moment; the call itself is real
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

function speak(text, rate) {
  if (!("speechSynthesis" in window)) return;
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = "en-US";
  utterance.rate = rate;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(utterance);
}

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

function renderWord(token, flagged, intervention) {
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
  if (id === "phoneme_audio_cue" || id === "pronunciation_playback") {
    // Browser speech stands in for the app's audio: slowed for the target sound, normal
    // pace for the whole word.
    const rate = id === "phoneme_audio_cue" ? 0.5 : 0.9;
    const button = el("button", { class: "speaker", title: intervention.label,
      onclick: () => speak(token.text, rate) }, "\u{1F50A}");
    word.append(button);
    setTimeout(() => speak(token.text, rate), 250);
  }
  return word;
}

function renderSentence(segment, flagged = new Set(), onWord = new Map()) {
  const sentence = $("sentence");
  clearInterval(state.pacer);
  sentence.replaceChildren();
  sentence.className = "sentence";
  for (const [id, cls] of Object.entries(PERSISTENT_LAYOUT)) {
    if (state.persistent.has(id)) sentence.classList.add(cls);
  }
  const draw = (token) => (token.word_index === null
    ? document.createTextNode(token.text)
    : renderWord(token, flagged.has(token.word_index), onWord.get(token.word_index)));
  if (state.persistent.has("sentence_shortening")) {
    for (const chunk of chunkTokens(segment.tokens)) {
      sentence.append(el("span", { class: "chunk" }, ...chunk.map(draw)));
    }
  } else {
    sentence.append(...segment.tokens.map(draw));
  }
  if (state.persistent.has("paced_word_highlight")) {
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

function supportCard(item, error) {
  const persistent = item.delivery === "persistent";
  return el("div", { class: "card support" },
    el("div", { class: "icon" }, MODALITY_ICON[item.modality] ?? "✨"),
    el("div", {},
      el("div", { class: "what" }, item.label),
      el("div", { class: "why" }, `Support for ${error ? errorLine(error) : `"${item.word}"`}`
        + (persistent ? " - stays on for the rest of the story" : " - just for this word")),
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

function showResult(segment, interventions) {
  const flagged = new Set(segment.candidate_errors.map(errorIndex));
  const onWord = new Map();
  const cards = [];
  const handled = new Set();
  for (const item of interventions) {
    const i = segment.candidate_errors.findIndex((e, n) => !handled.has(n)
      && e.type === item.error_type && errorWord(e) === item.word);
    if (i >= 0) handled.add(i);
    const error = segment.candidate_errors[i];
    if (item.delivery === "persistent") state.persistent.set(item.intervention_id, item.label);
    else if (error) onWord.set(errorIndex(error), item);
    cards.push(supportCard(item, error));
    state.log.push({ number: segment.number, item });
  }
  segment.candidate_errors.forEach((error, n) => {
    if (handled.has(n)) return;
    const reason = segment.not_acted_on[n]
      ?? (interventions.length ? "the engine chose to support another error in this sentence first"
        : "no support was chosen this time");
    cards.push(quietCard(error, reason));
  });
  if (!segment.candidate_errors.length) {
    cards.push(el("div", { class: "card clean" }, el("div", { class: "icon" }, "✔️"),
      el("div", {}, el("div", { class: "what" }, "Read smoothly - no support needed"))));
  }
  renderSentence(segment, flagged, onWord);
  $("feedback").replaceChildren(...cards);
  renderSupports();
}

function renderSupports() {
  const box = $("supports");
  box.hidden = state.persistent.size === 0;
  box.replaceChildren("Supports switched on:",
    ...[...state.persistent.values()].map((label) => el("span", { class: "tag" }, label)));
}

function renderProgress() {
  $("progress").replaceChildren(...data.segments.map((_, i) => el("span", {
    class: i < state.index ? "done" : i === state.index ? "current" : "",
  })));
}

// --- the flow ----------------------------------------------------------------------------------

function freshState(mode = "scripted") {
  return { session: null, index: -1, read: false, persistent: new Map(), log: [], pacer: null,
    mode, take: 0, recorder: null, busy: false };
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
  updateIllustration(segment);
  renderSentence(segment);
  $("feedback").replaceChildren();
  $("heard").hidden = true;
  if (state.mode === "scripted") await readCurrent();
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

// "Read it yourself": first press starts the mic, second press stops it and sends the take.
async function recordOrSend() {
  if (!state.recorder) {
    state.recorder = await startRecording();
    return;
  }
  const recorder = state.recorder;
  state.recorder = null;
  const wav = await recorder.stop();
  const segment = data.segments[state.index];
  state.take += 1;
  $("listening").hidden = false;
  try {
    const result = await client.listen(state.session, segment.segment_id, state.take, wav);
    state.read = true;
    // Rendered exactly like a scripted sentence, with what the models heard as its errors.
    showResult({ ...segment, candidate_errors: result.candidate_errors,
      not_acted_on: result.not_acted_on }, result.segment.interventions);
    $("heard").textContent = result.transcript
      ? `Heard: "${result.transcript}"` : "Heard: (no words recognised)";
    $("heard").hidden = false;
  } finally {
    $("listening").hidden = true;
  }
}

async function finish() {
  clearInterval(state.pacer);
  const closed = await client.close(state.session);
  const stat = (value, label) => el("div", { class: "stat" }, el("b", {}, String(value)),
    el("span", {}, label));
  const list = el("ol", {}, ...state.log.map(({ number, item }) =>
    el("li", {}, `Sentence ${number}: "${item.word}" - ${item.label}`)));
  $("summary").replaceChildren(
    el("h2", {}, "Story finished"),
    el("div", { class: "stats" },
      stat(closed.segments, state.mode === "mic" ? "readings sent" : "sentences read"),
      stat(closed.interventions_shown, "supports shown"),
      stat(closed.unresolved_counts.session_ended ?? 0, "still waiting at the end"),
      stat(closed.unresolved_counts.inconclusive ?? 0, "unclear outcome")),
    list,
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
  const record = $("record");
  const mic = state?.mode === "mic";
  if (!inStory()) next.textContent = state?.index >= 0 ? "Read again" : "Start reading";
  else if (!state.read) next.textContent = mic ? "Next sentence →" : "Try again";
  else if (state.index === data.segments.length - 1) next.textContent = "Finish reading";
  else next.textContent = "Next sentence →";
  // In mic mode a sentence has to be read (at least once) before moving on.
  next.disabled = state.busy || !!state.recorder || (inStory() && mic && !state.read);

  record.hidden = !(inStory() && mic);
  record.disabled = state.busy && !state.recorder;
  record.classList.toggle("recording", !!state.recorder);
  if (state.recorder) record.textContent = "■ Stop - I've finished reading";
  else record.textContent = state.take ? "\u{1F3A4} Read it again" : "\u{1F3A4} Read it aloud";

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

function onRecord() {
  if (state.busy) return undefined; // a take is being sent
  if (state.recorder) return run(recordOrSend); // stop + send
  return run(async () => {
    await recordOrSend(); // start
    state.busy = false; // stays clickable to stop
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
  $("record").addEventListener("click", onRecord);
  updateControls();
}

init();
