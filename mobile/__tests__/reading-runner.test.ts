// The reading-session runner is pure, so it is tested by feeding it events: no screen, no network,
// no microphone.
import {
  ApiError,
  type ReadingPassage,
  type ReadingSessionClosed,
  type SegmentListened,
  type TriggeredIntervention,
} from '../src/api/client';
import { FAKE_PASSAGE } from '../src/api/fake';
import {
  type Event,
  initialState,
  isRecording,
  reducer,
  type SentenceView,
  type State,
  viewOf,
} from '../src/reading-session/runner';

type ReplyBody = Event extends infer E ? (E extends { id: number } ? Omit<E, 'id'> : never) : never;

/** Answers the open call. */
const reply = (state: State, event: ReplyBody) =>
  reducer(state, { ...event, id: state.request!.id } as Event);

const refuse = (state: State, status: number, code: string) =>
  reply(state, { type: 'failed', error: new ApiError(status, code, 'why') });

const PASSAGE: ReadingPassage = FAKE_PASSAGE;

const support = (
  intervention_id: string,
  word: string | null,
  delivery = 'transient',
  error_type = 'phonological_substitution',
): TriggeredIntervention => ({
  error_type,
  intervention_id,
  word,
  label: intervention_id,
  modality: delivery === 'persistent' ? 'text_layout' : 'visual_cue',
  delivery,
});

const listened = (
  interventions: TriggeredIntervention[] = [],
  candidate_errors: Record<string, unknown>[] = [],
): SegmentListened => ({
  reading_session_id: 4,
  segment_id: 'x',
  position: 1,
  replayed: false,
  interventions,
  analysis: { status: 'final', transcript: '', candidate_errors },
});

const CLOSED = { reading_session_id: 4, status: 'completed' } as ReadingSessionClosed;

const opened = () => reply(initialState(4), { type: 'passage', passage: PASSAGE });

/** The take ends by itself with a recording. */
const took = (state: State, wav_base64 = 'UklGRg==') =>
  reducer(state, { type: 'took', takeNo: state.takeNo, wav_base64 });

/** Reads the sentence on screen: take, reply, kind words shown. */
function read(state: State, interventions: TriggeredIntervention[] = [], errors = []): State {
  const after = reply(took(state), { type: 'read', result: listened(interventions, errors) });
  return reducer(after, { type: 'afterShown', stepNo: after.stepNo });
}

const sentenceView = (state: State) => viewOf(state) as SentenceView;

// --- opening ----------------------------------------------------------------------------------

test('begins by asking for the passage', () => {
  const state = initialState(4);

  expect(state.request).toMatchObject({ type: 'passage', sessionId: 4 });
  expect(viewOf(state).screen).toBe('loading');
  expect(isRecording(state)).toBe(false);
});

test('shows the first sentence and listens at once (hands-free)', () => {
  const state = opened();

  expect(state.request).toBeNull();
  const view = sentenceView(state);
  expect(view).toMatchObject({ screen: 'sentence', number: 1, total: 3, phase: 'listening' });
  expect(view.sentence).toBe(PASSAGE.sentences[0]);
  expect(isRecording(state)).toBe(true);
});

test('a passage with no sentences is closed straight away', () => {
  const state = reply(initialState(4), { type: 'passage', passage: { ...PASSAGE, sentences: [] } });

  expect(state.request).toMatchObject({ type: 'close', sessionId: 4 });
  expect(viewOf(state).screen).toBe('closing');
});

// --- one sentence ------------------------------------------------------------------------------

test('the take sends the sentence it was for, by its own segment id', () => {
  const state = took(opened(), 'AAAA');

  expect(state.request).toMatchObject({
    type: 'listen',
    sessionId: 4,
    body: { segment_id: 'FAKE-s01', reference_text: PASSAGE.sentences[0].text, wav_base64: 'AAAA' },
  });
  expect(sentenceView(state).phase).toBe('sending');
  expect(isRecording(state)).toBe(false);
});

test('an empty take, a take from before, or a second take while sending is ignored', () => {
  const state = opened();

  expect(took(state, '')).toBe(state);
  expect(reducer(state, { type: 'took', takeNo: state.takeNo - 1, wav_base64: 'AAAA' })).toBe(state);
  const sending = took(state);
  expect(took(sending)).toBe(sending);
});

test('after a reading come the kind words, then the next sentence', () => {
  const after = reply(took(opened()), { type: 'read', result: listened() });

  expect(sentenceView(after).phase).toBe('after');
  expect(isRecording(after)).toBe(false);

  const next = reducer(after, { type: 'afterShown', stepNo: after.stepNo });
  expect(sentenceView(next)).toMatchObject({ number: 2, phase: 'listening' });
  expect(next.takeNo).toBeGreaterThan(after.takeNo);
});

test('a late timer from an earlier step changes nothing', () => {
  const after = reply(took(opened()), { type: 'read', result: listened() });

  expect(reducer(after, { type: 'afterShown', stepNo: after.stepNo - 1 })).toBe(after);
  expect(reducer(opened(), { type: 'afterShown', stepNo: opened().stepNo })).toEqual(opened());
});

test('after the last sentence the session is closed, then the story is finished', () => {
  let state = opened();
  for (let n = 0; n < PASSAGE.sentences.length; n += 1) {
    expect(sentenceView(state).number).toBe(n + 1);
    state = read(state);
  }

  expect(state.request).toMatchObject({ type: 'close', sessionId: 4 });
  expect(viewOf(state).screen).toBe('closing');
  state = reply(state, { type: 'closed', closed: CLOSED });
  expect(viewOf(state)).toEqual({ screen: 'finished', closed: CLOSED });
});

test('a reply to anything but the open call is out of date', () => {
  const sending = took(opened());
  const stale = reducer(sending, { id: sending.request!.id - 1, type: 'read', result: listened() });

  expect(stale).toBe(sending);
});

// --- silence and readings that could not be used -----------------------------------------------

test('no voice for a while: a gentle prompt and a fresh take, nothing sent', () => {
  const state = opened();
  const prompted = reducer(state, { type: 'silence', takeNo: state.takeNo });

  expect(prompted.request).toBeNull();
  expect(sentenceView(prompted).prompted).toBe(true);
  expect(prompted.takeNo).toBe(state.takeNo + 1);
  expect(isRecording(prompted)).toBe(true);

  const spoke = reducer(prompted, { type: 'spoke', takeNo: prompted.takeNo });
  expect(sentenceView(spoke).prompted).toBe(false);
});

test('silence from an old take is ignored', () => {
  const state = opened();

  expect(reducer(state, { type: 'silence', takeNo: state.takeNo - 1 })).toBe(state);
});

test('a reading that could not be used asks gently, then listens again on closing', () => {
  const notHeard = reply(took(opened()), { type: 'notHeard' });

  expect(sentenceView(notHeard)).toMatchObject({ phase: 'listening', notHeard: true });
  expect(isRecording(notHeard)).toBe(false); // the popup is up

  const again = reducer(notHeard, { type: 'popupClosed' });
  expect(sentenceView(again).notHeard).toBe(false);
  expect(again.takeNo).toBe(notHeard.takeNo + 1);
  expect(isRecording(again)).toBe(true);
  // The same sentence, by the same segment id: nothing was stored for it.
  expect(took(again).request).toMatchObject({ body: { segment_id: 'FAKE-s01' } });
});

test('closing a popup that is not up changes nothing', () => {
  const state = opened();

  expect(reducer(state, { type: 'popupClosed' })).toBe(state);
});

// --- the app's own voice ---------------------------------------------------------------------

test('the microphone is off while the app speaks, and a fresh take starts after', () => {
  const state = opened();
  const speaking = reducer(state, { type: 'speaking', speaking: true });

  expect(isRecording(speaking)).toBe(false);
  expect(sentenceView(speaking).recording).toBe(false);
  // A take that ended as the app began to speak is not sent.
  expect(took(speaking)).toBe(speaking);

  const done = reducer(speaking, { type: 'speaking', speaking: false });
  expect(isRecording(done)).toBe(true);
  expect(done.takeNo).toBe(speaking.takeNo + 1);
  expect(reducer(done, { type: 'speaking', speaking: false })).toBe(done);
});

// --- the microphone cannot be used -------------------------------------------------------------

test('no microphone: a grown-up is asked, and a retry tries the microphone again', () => {
  const state = opened();
  const noMic = reducer(state, { type: 'micFailed', takeNo: state.takeNo });

  expect(viewOf(noMic).screen).toBe('noMic');
  expect(isRecording(noMic)).toBe(false);
  const retried = reducer(noMic, { type: 'retry' });
  expect(viewOf(retried).screen).toBe('sentence');
  expect(retried.takeNo).toBe(noMic.takeNo + 1);
  expect(reducer(state, { type: 'micFailed', takeNo: state.takeNo - 1 })).toBe(state);
});

// --- calls that do not go through --------------------------------------------------------------

test('speech models not ready: please wait, and a retry has the sentence read again', () => {
  const failed = refuse(took(opened()), 503, 'speech_unavailable');

  expect(viewOf(failed).screen).toBe('waiting');
  const retried = reducer(failed, { type: 'retry' });
  // Never sent again by itself: the child reads it again, under the same segment id.
  expect(retried.request).toBeNull();
  expect(sentenceView(retried)).toMatchObject({ phase: 'listening', number: 1 });
  expect(isRecording(retried)).toBe(true);
});

test.each([
  ['passage', (s: State) => s],
  ['close', (s: State) => s],
])('a %s call that failed is made again on retry', (type) => {
  let state = initialState(4);
  if (type === 'close') {
    state = reply(state, { type: 'passage', passage: { ...PASSAGE, sentences: [] } });
  }
  const failed = refuse(state, 0, 'network_error');

  expect(viewOf(failed).screen).toBe('problem');
  const retried = reducer(failed, { type: 'retry' });
  expect(retried.request).toMatchObject({ type });
  expect(retried.request!.id).toBeGreaterThan(state.request!.id);
});

test.each([
  [404, 'http_error'],
  [409, 'session_not_in_progress'],
])('%i %s cannot be retried: the only way is back', (status, code) => {
  const failed = refuse(took(opened()), status, code);

  expect(viewOf(failed).screen).toBe('stuck');
  expect(reducer(failed, { type: 'retry' })).toBe(failed);
});

test('a retry with nothing to retry changes nothing', () => {
  const state = opened();

  expect(reducer(state, { type: 'retry' })).toBe(state);
});

// --- supports: shown on the NEXT sentence, never the one just read ------------------------------

test('a word cue chosen after sentence 1 is drawn on sentence 2, not on sentence 1', () => {
  const sending = took(opened());
  const after = reply(sending, {
    type: 'read',
    result: listened([support('syllable_highlight', 'little')]),
  });

  // Still on sentence 1: nothing drawn on it.
  expect(sentenceView(after).onWord).toEqual({});
  const next = reducer(after, { type: 'afterShown', stepNo: after.stepNo });
  const view = sentenceView(next);
  const little = view.sentence.tokens.find((t) => t.text === 'little')!;
  expect(view.number).toBe(2);
  expect(view.onWord[little.word_index!]).toMatchObject({ intervention_id: 'syllable_highlight' });
});

test('a cue on a word in both sentences is drawn on the next one only, never on the one read', () => {
  // "a" is in sentence 1 ("on a log") and sentence 2 ("saw a little bug").
  const after = reply(took(opened()), {
    type: 'read',
    result: listened([support('pronunciation_playback', 'a')]),
  });
  const indexOfA = (view: SentenceView) => view.sentence.tokens.find((t) => t.text === 'a')!.word_index!;

  const first = sentenceView(after);
  expect(first.number).toBe(1);
  expect(first.onWord[indexOfA(first)]).toBeUndefined();
  expect(first.onWord).toEqual({});

  const second = sentenceView(reducer(after, { type: 'afterShown', stepNo: after.stepNo }));
  expect(second.number).toBe(2);
  expect(second.onWord[indexOfA(second)]).toMatchObject({ intervention_id: 'pronunciation_playback' });
});

test('a persistent support switches on from the next sentence and stays on', () => {
  const spacing = support('spacing', null, 'persistent', 'hesitation');
  const after = reply(took(opened()), { type: 'read', result: listened([spacing]) });

  expect(sentenceView(after).persistent).toEqual([]);
  const second = reducer(after, { type: 'afterShown', stepNo: after.stepNo });
  expect(sentenceView(second).persistent).toMatchObject([{ intervention_id: 'spacing' }]);
  const third = read(second);
  expect(sentenceView(third).persistent).toMatchObject([{ intervention_id: 'spacing' }]);
});

test('a cue whose word is not in the next sentence is shown on its own first', () => {
  const after = reply(took(opened()), {
    type: 'read',
    result: listened([support('pronunciation_playback', 'garden')]),
  });
  const cue = reducer(after, { type: 'afterShown', stepNo: after.stepNo });

  expect(viewOf(cue)).toMatchObject({ screen: 'cue', cue: { word: 'garden' } });
  expect(isRecording(cue)).toBe(false);
  expect(reducer(cue, { type: 'cueShown', stepNo: cue.stepNo - 1 })).toBe(cue);

  const sentence = reducer(cue, { type: 'cueShown', stepNo: cue.stepNo });
  expect(sentenceView(sentence)).toMatchObject({ number: 2, phase: 'listening' });
  expect(isRecording(sentence)).toBe(true);
});

test('two cues on their own are shown one after the other', () => {
  const after = reply(took(opened()), {
    type: 'read',
    result: listened([
      support('pronunciation_playback', 'garden'),
      support('phoneme_audio_cue', 'window'),
    ]),
  });
  const first = reducer(after, { type: 'afterShown', stepNo: after.stepNo });
  const second = reducer(first, { type: 'cueShown', stepNo: first.stepNo });

  expect(viewOf(first)).toMatchObject({ screen: 'cue', cue: { word: 'garden' } });
  expect(viewOf(second)).toMatchObject({ screen: 'cue', cue: { word: 'window' } });
});

test('a cue with no word to show is left out', () => {
  const after = reply(took(opened()), {
    type: 'read',
    result: listened([support('pronunciation_playback', null, 'transient', 'omission')]),
  });

  expect(viewOf(reducer(after, { type: 'afterShown', stepNo: after.stepNo })).screen).toBe(
    'sentence',
  );
});

test('a syllable cue for a word not in the next sentence goes on its multi-syllable words', () => {
  const after = reply(took(opened()), {
    type: 'read',
    result: listened(
      [support('syllable_highlight', 'hen')],
      [{ type: 'phonological_substitution', word: 'hen', expected: 'g' }],
    ),
  });
  const view = sentenceView(reducer(after, { type: 'afterShown', stepNo: after.stepNo }));
  const cued = view.sentence.tokens.filter((t) => t.word_index! in view.onWord).map((t) => t.text);

  // Sentence 2's one multi-syllable word; the same-sound fallback is not needed here
  // (reading-supports.test.ts covers it).
  expect(cued).toEqual(['little']);
});
