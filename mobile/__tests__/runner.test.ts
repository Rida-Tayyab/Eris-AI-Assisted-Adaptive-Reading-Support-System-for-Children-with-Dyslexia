// The runner is pure, so it is tested by feeding it events: no screen, no network.
import { ApiError, type SessionResult, type Step } from '../src/api/client';
import { FAKE_STEPS } from '../src/api/fake';
import { type Event, initialState, reducer, type State, viewOf } from '../src/assessment/runner';

const [MIC, PRACTICE, TAP, CHOICE, TRANSITION, PASSAGE, QUESTION] = FAKE_STEPS as Step[];
const FINISHED: Step = { session_id: 1, kind: 'finished', item: null, progress: null };
const RESULT = { session_id: 1, status: 'finished' } as SessionResult;

type Reply = Event extends infer E ? (E extends { id: number } ? Omit<E, 'id'> : never) : never;

/** Answers the open call. */
const reply = (state: State, event: Reply) =>
  reducer(state, { ...event, id: state.request!.id } as Event);

const refuse = (state: State, status: number, code: string, details = {}) =>
  reply(state, { type: 'failed', error: new ApiError(status, code, 'why', details) });

const showing = (step: Step) => reply(initialState(7), { type: 'step', step });

const tap = (state: State, chosen_option = 'm'): State =>
  reducer(state, { type: 'tap', stepNo: state.stepNo, chosen_option });

const listen = (state: State): State =>
  reducer(state, { type: 'listen', stepNo: state.stepNo });

const micCheck = (state: State): State =>
  reducer(state, { type: 'micCheck', stepNo: state.stepNo });

test('begins by starting a session for the child', () => {
  const state = initialState(7);

  expect(state.request).toMatchObject({ type: 'start', childId: 7 });
  expect(viewOf(state).screen).toBe('loading');
});

test('resumes the open session instead of starting a second one', () => {
  const state = refuse(initialState(7), 409, 'session_in_progress', { session_id: 9 });

  expect(state.request).toMatchObject({ type: 'next', sessionId: 9 });
  expect(viewOf(state).screen).toBe('loading');
});

test.each<[string, Step, string]>([
  ['mic check', MIC, 'mic_check'],
  ['practice item', PRACTICE, 'speech'],
  ['tap item', TAP, 'tap'],
  ['choice item', CHOICE, 'tap'],
  ['spoken item opening a stage', TRANSITION, 'speech'],
  ['passage', PASSAGE, 'passage'],
  ['comprehension question', QUESTION, 'question'],
])('a %s goes to the %s screen', (_name, step, screen) => {
  expect(viewOf(showing(step))).toEqual({ screen, step });
});

test('finished: calls finish, then shows the result', () => {
  const finishing = showing(FINISHED);

  expect(finishing.request).toMatchObject({ type: 'finish', sessionId: 1 });
  expect(viewOf(finishing).screen).toBe('loading');
  const done = reply(finishing, { type: 'result', result: RESULT });
  expect(viewOf(done)).toEqual({ screen: 'result', result: RESULT });
  expect(done.request).toBeNull();
});

test('a session that is already finished has its result read instead', () => {
  const state = refuse(showing(FINISHED), 409, 'session_finished');

  expect(state.request).toMatchObject({ type: 'result', sessionId: 1 });
});

test.each<[string, Step, (state: State) => State, string]>([
  ['mic check', MIC, micCheck, 'micCheck'],
  ['passage', PASSAGE, listen, 'listen'],
  ['tap item', CHOICE, tap, 'tap'],
  ['question', QUESTION, tap, 'tap'],
])('after a stored %s answer, asks for the next item', (_name, step, send, type) => {
  const sent = send(showing(step));
  expect(sent.request).toMatchObject({ type, sessionId: 1 });

  const stored = reply(sent, { type: 'stored' });
  expect(stored.request).toMatchObject({ type: 'next', sessionId: 1 });
});

test('a spoken answer names the served item and sends no recording', () => {
  const { item_id, target } = PRACTICE.item!;

  expect(listen(showing(PRACTICE)).request).toMatchObject({ body: { item_id, target } });
  expect(micCheck(showing(MIC)).request).toEqual(expect.not.objectContaining({ body: expect.anything() }));
});

test.each<[string, Step, (state: State) => State]>([
  ['mic check', MIC, micCheck],
  ['passage', PASSAGE, listen],
])('a %s reply that carries the next step shows it without another call', (_name, step, send) => {
  const shown = reply(send(showing(step)), { type: 'step', step: CHOICE });

  expect(shown.request).toBeNull();
  expect(viewOf(shown)).toEqual({ screen: 'tap', step: CHOICE });
});

const carryOn = (state: State, stepNo = state.stepNo): State =>
  reducer(state, { type: 'carryOn', stepNo });

test('a stored spoken word waits for the screen before the next step', () => {
  const heard = reply(listen(showing(PRACTICE)), { type: 'stored', next: CHOICE });

  expect(heard).toMatchObject({ stored: { next: CHOICE }, request: null });
  expect(viewOf(heard)).toEqual({ screen: 'speech', step: PRACTICE });
  expect(listen(heard)).toBe(heard);
  expect(carryOn(heard, heard.stepNo - 1)).toBe(heard);

  const moved = carryOn(heard);
  expect(moved).toMatchObject({ stored: null, request: null });
  expect(viewOf(moved)).toEqual({ screen: 'tap', step: CHOICE });
  expect(carryOn(moved)).toBe(moved);
});

test('without the next step in the reply, carrying on asks for it once', () => {
  const asked = carryOn(reply(listen(showing(PRACTICE)), { type: 'stored' }));

  expect(asked.request).toMatchObject({ type: 'next', sessionId: 1 });
  expect(carryOn(asked)).toBe(asked);
  expect(listen(asked)).toBe(asked);
});

test('carrying on past the last spoken word finishes the session', () => {
  const last = carryOn(reply(listen(showing(PRACTICE)), { type: 'stored', next: FINISHED }));

  expect(last.request).toMatchObject({ type: 'finish', sessionId: 1 });
});

test('a quiet mic check keeps the mic check up and asks to move closer', () => {
  const state = reply(micCheck(showing(MIC)), { type: 'notHeard' });

  expect(state).toMatchObject({ notHeard: 1, request: null });
  expect(viewOf(state).screen).toBe('mic_check');
});

test('an answer names the served item', () => {
  const { item_id, target, attempt_no } = QUESTION.item!;

  expect(tap(showing(QUESTION), 'a').request).toMatchObject({
    body: { item_id, target, attempt_no, chosen_option: 'a' },
  });
});

test.each<[string, Step, (state: State) => State]>([
  ['tap', CHOICE, tap],
  ['listen', PRACTICE, listen],
  ['mic check', MIC, micCheck],
])('no double submit: a second %s is ignored while the call is open', (_name, step, send) => {
  const sent = send(showing(step));

  expect(send(sent)).toBe(sent);
});

test('blocks answers until the next item arrives, and ones made for an earlier step', () => {
  const first = showing(CHOICE);
  const waiting = reply(tap(first), { type: 'stored' });
  expect(tap(waiting)).toBe(waiting);

  const second = reply(waiting, { type: 'step', step: CHOICE });
  expect(reducer(second, { type: 'tap', stepNo: first.stepNo, chosen_option: 'm' })).toBe(second);
});

test('ignores an answer of the wrong kind for the screen', () => {
  const state = showing(CHOICE);

  expect(listen(state)).toBe(state);
});

test('ignores a reply to an earlier call', () => {
  const state = tap(showing(CHOICE));

  expect(reducer(state, { type: 'stored', id: state.request!.id - 1 })).toBe(state);
});

test('when nothing is heard, the same item stays and can be answered again', () => {
  const state = reply(listen(showing(PRACTICE)), { type: 'notHeard' });

  expect(state).toMatchObject({ notHeard: 1, request: null, stepNo: 1 });
  expect(viewOf(state).screen).toBe('speech');
  expect(listen(state).request).toMatchObject({ type: 'listen' });
});

test('503 speech_unavailable waits; retry shows the item again and sends nothing', () => {
  const waiting = refuse(listen(showing(PRACTICE)), 503, 'speech_unavailable');
  expect(viewOf(waiting).screen).toBe('waiting');
  expect(waiting.request).toBeNull();
  expect(listen(waiting)).toBe(waiting);

  const retried = reducer(waiting, { type: 'retry' });
  expect(retried.request).toMatchObject({ type: 'next', sessionId: 1 });
  expect(viewOf(retried).screen).toBe('loading');
  expect(reducer(retried, { type: 'retry' })).toBe(retried);
});

test('another call that does not go through is retried as it was', () => {
  const state = refuse(initialState(7), 0, 'network_error');
  expect(viewOf(state).screen).toBe('problem');

  expect(reducer(state, { type: 'retry' }).request).toMatchObject({ type: 'start', childId: 7 });
});

test.each(['item_not_served', 'assessment_done', 'session_finished'])(
  'an answer refused with %s asks what is served now',
  (code) => {
    const state = refuse(tap(showing(CHOICE)), 409, code);

    expect(state.request).toMatchObject({ type: 'next', sessionId: 1 });
  },
);

test('a session from older rules is closed and a new one started', () => {
  const resumed = refuse(initialState(7), 409, 'session_in_progress', { session_id: 9 });
  const closing = refuse(resumed, 409, 'config_changed');
  expect(closing.request).toMatchObject({ type: 'finish', sessionId: 9 });

  const restarted = reply(closing, { type: 'result', result: RESULT });
  expect(restarted.request).toMatchObject({ type: 'start', childId: 7 });
  expect(restarted.result).toBeNull();
});

test('a session that runs out of content is closed and ends', () => {
  const closing = refuse(reply(tap(showing(CHOICE)), { type: 'stored' }), 409, 'content_exhausted');
  expect(closing.request).toMatchObject({ type: 'finish', sessionId: 1 });

  expect(viewOf(reply(closing, { type: 'result', result: RESULT })).screen).toBe('result');
});
