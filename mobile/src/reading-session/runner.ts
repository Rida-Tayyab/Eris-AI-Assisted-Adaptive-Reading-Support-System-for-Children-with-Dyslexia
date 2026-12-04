// A reading session as a pure reducer: no UI, no network, no microphone, no timers. It says which
// call to make next (state.request), whether the microphone should be on (isRecording) and which
// screen to show (viewOf). useReadingSession.ts makes the calls, runs the recorder and the timers.
//
// Hands-free: once the story is open no button is needed. Each sentence is listened to as soon as
// it is shown, the take ends by itself after the reader's pause, the reading is sent, a few kind
// words are shown, and the next sentence follows; the session is closed after the last one.
// Which supports to show is always the backend's decision; supports.ts only decides where.
import type {
  ApiError,
  ListenSegmentBody,
  PassageSentence,
  ReadingPassage,
  ReadingSessionClosed,
  SegmentListened,
} from '../api/client';
import { afterReading, deliver, emptyFlow, type Flow, type OnWord, type Support } from './supports';

export type Call =
  | { type: 'passage'; sessionId: number }
  | { type: 'listen'; sessionId: number; body: ListenSegmentBody }
  | { type: 'close'; sessionId: number };

export type Request = Call & { id: number };

/**
 * loading: getting the passage. cue: a support shown on its own before the sentence.
 * listening: the sentence is up and the microphone takes the reading. sending: the reading is
 * with the speech models. after: kind words, then the next sentence. closing: the session is
 * being closed. finished: the story is done.
 */
export type Phase = 'loading' | 'cue' | 'listening' | 'sending' | 'after' | 'closing' | 'finished';

export type State = {
  sessionId: number;
  passage: ReadingPassage | null;
  /** The sentence on screen, 0-based; -1 before the first. */
  index: number;
  phase: Phase;
  /** Goes up with everything new on screen; a timer names the step it was started for. */
  stepNo: number;
  /** Goes up for every fresh take; the recorder's events name the take they are about. */
  takeNo: number;
  /** Supports waiting for the next sentence, and those switched on. */
  flow: Flow;
  /** The word cues on the sentence on screen. */
  onWord: OnWord;
  /** Cues still to be shown on their own before this sentence. */
  cues: Support[];
  /** Nothing was heard for a while: a gentle prompt is shown. */
  prompted: boolean;
  /** The reading could not be used (nothing was stored): "One more time?" is up. */
  notHeard: boolean;
  /** The app is reading something aloud: the microphone is off meanwhile. */
  appSpeaking: boolean;
  /** No microphone could be opened. */
  noMic: boolean;
  /** The one open call. While it is set, no other answer is accepted. */
  request: Request | null;
  lastId: number;
  /** The call that did not go through, waiting for a retry. */
  problem: { call: Call; error: ApiError } | null;
  closed: ReadingSessionClosed | null;
};

/** What comes back from a call. `id` names the request it answers. */
export type Reply = { id: number } & (
  | { type: 'passage'; passage: ReadingPassage }
  | { type: 'read'; result: SegmentListened }
  | { type: 'notHeard' } // the reading could not be used; nothing was stored
  | { type: 'closed'; closed: ReadingSessionClosed }
  | { type: 'failed'; error: ApiError }
);

/** What the recorder, the timers and the screen can send. */
export type Signal =
  | { type: 'took'; takeNo: number; wav_base64: string } // the take ended by itself
  | { type: 'spoke'; takeNo: number } // the reader's voice was heard
  | { type: 'silence'; takeNo: number } // no voice for a while
  | { type: 'micFailed'; takeNo: number }
  | { type: 'cueShown'; stepNo: number }
  | { type: 'afterShown'; stepNo: number }
  | { type: 'speaking'; speaking: boolean } // the app started or stopped reading aloud
  | { type: 'popupClosed' }
  | { type: 'retry' };

export type Event = Reply | Signal;

export type SentenceView = {
  screen: 'sentence';
  sentence: PassageSentence;
  /** 1-based, and how many sentences the story has. */
  number: number;
  total: number;
  phase: 'listening' | 'sending' | 'after';
  onWord: OnWord;
  persistent: Support[];
  prompted: boolean;
  notHeard: boolean;
  recording: boolean;
};

export type View =
  | { screen: 'loading' }
  | { screen: 'waiting' } // the speech models are not ready
  | { screen: 'problem' } // any other call that did not go through
  | { screen: 'stuck' } // a refusal that a retry cannot change: the only way is back
  | { screen: 'noMic' }
  | { screen: 'cue'; cue: Support }
  | SentenceView
  | { screen: 'closing' }
  | { screen: 'finished'; closed: ReadingSessionClosed | null };

type Problem = NonNullable<State['problem']>;

/** A refusal that would only come back again, however often the call was repeated. */
function isFinal({ error }: Problem) {
  // 404: no such reading session. Closed already: it takes no more readings.
  return error.status === 404 || error.code === 'session_not_in_progress';
}

function open(state: State, call: Call): State {
  const id = state.lastId + 1;
  return { ...state, lastId: id, request: { ...call, id }, problem: null };
}

export function initialState(sessionId: number): State {
  const empty: State = {
    sessionId,
    passage: null,
    index: -1,
    phase: 'loading',
    stepNo: 0,
    takeNo: 0,
    flow: emptyFlow(),
    onWord: {},
    cues: [],
    prompted: false,
    notHeard: false,
    appSpeaking: false,
    noMic: false,
    request: null,
    lastId: 0,
    problem: null,
    closed: null,
  };
  return open(empty, { type: 'passage', sessionId });
}

/** Should the microphone be taking the reading right now? */
export function isRecording(state: State): boolean {
  return (
    state.phase === 'listening' &&
    !state.appSpeaking &&
    !state.notHeard &&
    !state.noMic &&
    !state.problem &&
    !state.request
  );
}

const current = (state: State) => state.passage?.sentences[state.index] ?? null;

/** A fresh take of the sentence on screen. */
const listenAgain = (state: State): State => ({ ...state, takeNo: state.takeNo + 1 });

/** Show sentence `index`, with what the last reading queued for it (supports.ts). */
function present(state: State, index: number): State {
  const sentence = state.passage!.sentences[index];
  const { flow, onWord, standalone } = deliver(state.flow, sentence);
  // A cue with no word has nothing to show a child; the engine keeps its own record of it.
  const cues = standalone.filter((cue) => cue.word);
  return {
    ...state,
    index,
    flow,
    onWord,
    cues,
    phase: cues.length ? 'cue' : 'listening',
    stepNo: state.stepNo + 1,
    takeNo: state.takeNo + 1,
    prompted: false,
    notHeard: false,
  };
}

function closeSession(state: State): State {
  return open({ ...state, phase: 'closing' }, { type: 'close', sessionId: state.sessionId });
}

function signal(state: State, event: Signal): State {
  switch (event.type) {
    case 'took': {
      // Only the take that is running, and never an empty one.
      if (event.takeNo !== state.takeNo || !isRecording(state) || !event.wav_base64) return state;
      const sentence = current(state)!;
      return open(
        { ...state, phase: 'sending', prompted: false },
        {
          type: 'listen',
          sessionId: state.sessionId,
          // The sentence's own id: a retry after a lost reply gets the stored result back.
          body: {
            segment_id: sentence.segment_id,
            reference_text: sentence.text,
            wav_base64: event.wav_base64,
          },
        },
      );
    }
    case 'spoke':
      if (event.takeNo !== state.takeNo || !state.prompted) return state;
      return { ...state, prompted: false };
    case 'silence':
      // Nothing heard yet: a gentle prompt, and the take starts afresh (never sent empty).
      if (event.takeNo !== state.takeNo || !isRecording(state)) return state;
      return listenAgain({ ...state, prompted: true });
    case 'micFailed':
      if (event.takeNo !== state.takeNo || state.phase !== 'listening') return state;
      return { ...state, noMic: true };
    case 'cueShown': {
      if (event.stepNo !== state.stepNo || state.phase !== 'cue') return state;
      const cues = state.cues.slice(1);
      const step = { ...state, cues, stepNo: state.stepNo + 1 };
      return cues.length ? step : listenAgain({ ...step, phase: 'listening' });
    }
    case 'afterShown': {
      if (event.stepNo !== state.stepNo || state.phase !== 'after') return state;
      const last = state.index >= state.passage!.sentences.length - 1;
      return last ? closeSession(state) : present(state, state.index + 1);
    }
    case 'speaking': {
      if (event.speaking === state.appSpeaking) return state;
      const next = { ...state, appSpeaking: event.speaking };
      // The app has finished speaking: listen afresh (the take it interrupted was thrown away).
      return event.speaking ? next : listenAgain(next);
    }
    case 'popupClosed':
      return state.notHeard ? listenAgain({ ...state, notHeard: false }) : state;
    case 'retry': {
      if (state.noMic && !state.problem) return listenAgain({ ...state, noMic: false });
      if (!state.problem || isFinal(state.problem)) return state;
      const { call } = state.problem;
      // A reading is never sent again by itself: the child reads the sentence again when ready.
      if (call.type === 'listen') {
        return listenAgain({ ...state, problem: null, phase: 'listening' });
      }
      return open(state, call);
    }
  }
}

export function reducer(state: State, event: Event): State {
  if (!('id' in event)) return signal(state, event);

  // A reply to anything but the open call is out of date.
  const call = state.request;
  if (!call || event.id !== call.id) return state;
  const done = { ...state, request: null };

  switch (event.type) {
    case 'passage': {
      const loaded = { ...done, passage: event.passage };
      return event.passage.sentences.length ? present(loaded, 0) : closeSession(loaded);
    }
    case 'read':
      // What this reading chose is queued for the next sentence, never drawn on this one.
      return {
        ...done,
        phase: 'after',
        stepNo: state.stepNo + 1,
        flow: afterReading(
          state.flow,
          event.result.analysis?.candidate_errors ?? [],
          event.result.interventions,
        ),
      };
    case 'notHeard':
      return { ...done, phase: 'listening', notHeard: true };
    case 'closed':
      return { ...done, phase: 'finished', closed: event.closed };
    case 'failed':
      return { ...done, problem: { call, error: event.error } };
  }
}

export function viewOf(state: State): View {
  const { problem, phase } = state;
  if (problem) {
    if (isFinal(problem)) return { screen: 'stuck' };
    return { screen: problem.error.code === 'speech_unavailable' ? 'waiting' : 'problem' };
  }
  if (state.noMic) return { screen: 'noMic' };
  switch (phase) {
    case 'loading':
      return { screen: 'loading' };
    case 'cue':
      return { screen: 'cue', cue: state.cues[0] };
    case 'closing':
      return { screen: 'closing' };
    case 'finished':
      return { screen: 'finished', closed: state.closed };
    default:
      return {
        screen: 'sentence',
        sentence: current(state)!,
        number: state.index + 1,
        total: state.passage!.sentences.length,
        phase,
        onWord: state.onWord,
        persistent: state.flow.persistent,
        prompted: state.prompted,
        notHeard: state.notHeard,
        recording: isRecording(state),
      };
  }
}
