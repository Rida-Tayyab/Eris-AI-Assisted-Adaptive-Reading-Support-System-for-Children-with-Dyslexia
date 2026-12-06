// The assessment loop as a pure reducer: no UI, no network, no timers. It says which call to make
// next (state.request) and which screen to show (viewOf). useAssessment.ts makes the calls.
// What comes next in the assessment is always the backend's decision.
import type { ApiError, ListenBody, SessionResult, Step, TapBody } from '../api/client';

export type Item = NonNullable<Step['item']>;
export type ItemStep = Step & { item: Item };

export type Call =
  | { type: 'start'; childId: number }
  | { type: 'next'; sessionId: number }
  | { type: 'micCheck'; sessionId: number }
  | { type: 'listen'; sessionId: number; body: ListenBody }
  | { type: 'tap'; sessionId: number; body: TapBody }
  | { type: 'finish'; sessionId: number }
  | { type: 'result'; sessionId: number };

export type Request = Call & { id: number };

export type State = {
  childId: number;
  step: Step | null;
  /** Goes up with every step received, so a screen starts fresh even if the item is the same. */
  stepNo: number;
  /** The one open call. While it is set, no other answer is accepted. */
  request: Request | null;
  lastId: number;
  /** How many times nothing was heard for the step on screen. */
  notHeard: number;
  /** The answer on screen is in (a passed mic check, a spoken word); the app moves on when the
   * screen says so. */
  stored: { next?: Step } | null;
  /** The call that did not go through, waiting for a retry. */
  problem: { call: Call; error: ApiError } | null;
  /** Start a new session once the one being closed is gone. */
  restart: boolean;
  result: SessionResult | null;
};

/** What a screen can send. `stepNo` names the step it was shown for. The app never records:
 * micCheck and listen ask the server to listen now, on its microphone. */
export type Answer = { stepNo: number } & (
  | { type: 'micCheck' }
  | { type: 'listen' }
  | { type: 'tap'; chosen_option: string; response_time_ms?: number }
);

/** What comes back from a call. `id` names the request it answers. */
export type Reply = { id: number } & (
  | { type: 'step'; step: Step }
  | { type: 'stored'; next?: Step } // next: the following step, if the reply carried it
  | { type: 'notHeard' }
  | { type: 'result'; result: SessionResult }
  | { type: 'failed'; error: ApiError }
);

export type Event = Answer | Reply | { type: 'carryOn'; stepNo: number } | { type: 'retry' };

export type ItemScreenName = 'mic_check' | 'speech' | 'tap' | 'passage' | 'question';

export type View =
  | { screen: ItemScreenName; step: ItemStep }
  | { screen: 'loading' }
  | { screen: 'waiting' } // the speech models are not ready
  | { screen: 'problem' } // any other call that did not go through
  | { screen: 'stuck' } // a refusal that a retry cannot change: the only way is back
  | { screen: 'result'; result: SessionResult };

type Problem = NonNullable<State['problem']>;

/** A refusal that would only come back again, however often the call was repeated. */
function isFinal({ call, error: { code } }: Problem) {
  if (code === 'child_not_found' || code === 'session_not_found') return true;
  return call.type === 'start' && code === 'content_exhausted';
}

function problemScreen(problem: Problem): 'waiting' | 'stuck' | 'problem' {
  if (problem.error.code === 'speech_unavailable') return 'waiting';
  return isFinal(problem) ? 'stuck' : 'problem';
}

/** Which screen shows a step that has an item. */
export function itemScreen({ kind, item }: ItemStep): ItemScreenName {
  if (kind === 'mic_check') return 'mic_check';
  if (item.target === 'question') return 'question';
  switch (item.response_type) {
    case 'speech':
      return 'speech';
    case 'passage':
      return 'passage';
    case 'tap':
    case 'choice':
      return 'tap';
  }
}

export function viewOf({ result, problem, step }: State): View {
  if (result) return { screen: 'result', result };
  if (problem) return { screen: problemScreen(problem) };
  if (!step?.item) return { screen: 'loading' };
  const shown = step as ItemStep;
  return { screen: itemScreen(shown), step: shown };
}

function open(state: State, call: Call): State {
  const id = state.lastId + 1;
  return { ...state, lastId: id, request: { ...call, id }, problem: null };
}

export function initialState(childId: number): State {
  const empty: State = {
    childId,
    step: null,
    stepNo: 0,
    request: null,
    lastId: 0,
    notHeard: 0,
    stored: null,
    problem: null,
    restart: false,
    result: null,
  };
  return open(empty, { type: 'start', childId });
}

function isAnswer(call: Call) {
  return call.type === 'micCheck' || call.type === 'listen' || call.type === 'tap';
}

/** Turns what a screen sent into a call, or ignores it. */
function answer(state: State, event: Answer): State {
  // One call at a time (double taps, double "listen"), and only for the step on screen while it
  // still wants an answer.
  if (state.request || state.stored || event.stepNo !== state.stepNo) return state;
  const view = viewOf(state);
  if (!('step' in view)) return state;
  const sessionId = view.step.session_id;
  const { item_id, target, attempt_no } = view.step.item;
  const served = { item_id, target, attempt_no };

  switch (event.type) {
    case 'micCheck':
      if (view.screen !== 'mic_check') return state;
      return open(state, { type: 'micCheck', sessionId });
    case 'listen':
      if (view.screen !== 'speech' && view.screen !== 'passage') return state;
      return open(state, { type: 'listen', sessionId, body: { item_id, target } });
    case 'tap': {
      if (view.screen !== 'tap' && view.screen !== 'question') return state;
      const { chosen_option, response_time_ms } = event;
      return open(state, {
        type: 'tap',
        sessionId,
        body: { ...served, chosen_option, response_time_ms },
      });
    }
  }
}

/** Some refusals have a way forward; everything else waits for a retry. */
function failed(state: State, call: Call, error: ApiError): State {
  const { code } = error;

  if (call.type === 'start') {
    // The child has an open assessment (the app was closed part-way): carry on with it.
    const { session_id } = error.details;
    if (code === 'session_in_progress' && typeof session_id === 'number') {
      return open(state, { type: 'next', sessionId: session_id });
    }
  } else if (call.type === 'finish') {
    if (code === 'session_finished' || code === 'assessment_done') {
      return open(state, { type: 'result', sessionId: call.sessionId });
    }
  } else if (call.type !== 'result') {
    // This session cannot go on; closing it is the only way out. After a rules change a new
    // session can run, but missing content would only be missing again.
    if (code === 'config_changed' || code === 'content_exhausted') {
      const closing = { ...state, step: null, restart: code === 'config_changed' };
      return open(closing, { type: 'finish', sessionId: call.sessionId });
    }
    // The answer is for something the server has moved on from: ask what it serves now.
    const outOfDate = ['item_not_served', 'mic_check_not_due', 'session_finished', 'assessment_done'];
    if (isAnswer(call) && outOfDate.includes(code)) {
      return open(state, { type: 'next', sessionId: call.sessionId });
    }
  }
  return { ...state, request: null, problem: { call, error } };
}

/** Puts a step on screen. After the last one, the session is closed. */
function show(state: State, step: Step): State {
  const next: State = {
    ...state,
    step,
    stepNo: state.stepNo + 1,
    request: null,
    notHeard: 0,
    stored: null,
  };
  if (step.kind !== 'finished') return next;
  return open(next, { type: 'finish', sessionId: step.session_id });
}

/** After a stored answer: the step that came with the reply, or else ask for it. */
function moveOn(state: State, sessionId: number, next?: Step): State {
  return next ? show(state, next) : open(state, { type: 'next', sessionId });
}

export function reducer(state: State, event: Event): State {
  switch (event.type) {
    case 'micCheck':
    case 'listen':
    case 'tap':
      return answer(state, event);
    case 'carryOn': {
      const { step, stored, request, stepNo } = state;
      if (!step || !stored || request || event.stepNo !== stepNo) return state;
      return moveOn(state, step.session_id, stored.next);
    }
    case 'retry': {
      if (!state.problem || isFinal(state.problem)) return state;
      const { call } = state.problem;
      // An answer is never sent again by itself: the server is asked what to show, and the child
      // answers when they are ready. If it did arrive, the server serves the next item.
      const again: Call =
        call.type !== 'start' && isAnswer(call) ? { type: 'next', sessionId: call.sessionId } : call;
      return open({ ...state, step: null }, again);
    }
  }

  // A reply to anything but the open call is out of date.
  const call = state.request;
  if (!call || event.id !== call.id) return state;

  switch (event.type) {
    case 'step':
      return show(state, event.step);
    case 'stored':
      if (!('sessionId' in call)) return state;
      // A passed mic check and a spoken word wait, so the screen can say so before it moves on
      // (carryOn).
      if (call.type === 'micCheck' || (call.type === 'listen' && viewOf(state).screen === 'speech')) {
        return { ...state, request: null, stored: { next: event.next } };
      }
      // The screen stays up (and blocked) until the next step arrives.
      return moveOn(state, call.sessionId, event.next);
    case 'notHeard':
      // Nothing was stored (a quiet mic check, or the first time nothing was heard for an
      // item): the same step stays, and the screen asks the child to move closer.
      return { ...state, request: null, notHeard: state.notHeard + 1 };
    case 'result':
      if (state.restart) {
        return open({ ...state, restart: false }, { type: 'start', childId: state.childId });
      }
      return { ...state, request: null, result: event.result };
    case 'failed':
      return failed(state, call, event.error);
  }
}
