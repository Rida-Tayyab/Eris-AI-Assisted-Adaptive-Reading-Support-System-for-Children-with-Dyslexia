// One function per backend route. Every failure is thrown as an ApiError.
import { API_URL, FAKE_API, REQUEST_TIMEOUT_MS } from './config';
import { fakeFetch } from './fake';
import { LISTEN_TIMEOUT_S } from './limits';
import type { components } from './schema';

type Schemas = components['schemas'];
export type Child = Schemas['Child'];
export type ChildDetail = Schemas['ChildDetail'];
export type NewChild = Schemas['NewChild'];
export type Step = Schemas['StepOut'];
export type SessionStarted = Schemas['SessionStarted'];
export type ResponseStored = Schemas['ResponseStored'];
export type SessionResult = Schemas['SessionResultOut'];
export type LearnerProfile = Schemas['LearnerProfile'];
export type ReadingEnvironment = Schemas['ReadingEnvironment'];
// The fixed sets of values the backend sends. The wording tables in src/strings are keyed by
// these, so a value added to the API shows up as a type error there.
export type ReadingLevel = NonNullable<LearnerProfile['reading_profile']>;
export type InstructionalFocus = LearnerProfile['instructional_focus'][number];
export type ErrorType = LearnerProfile['top_error_types'][number];
export type SkillName = keyof Schemas['Skills'];
export type ReadingSessionStarted = Schemas['ReadingSessionStarted'];
export type ReadingPassage = Schemas['ReadingPassage'];
export type PassageSentence = Schemas['PassageSentence'];
export type PassageToken = Schemas['PassageToken'];
export type ListenSegmentBody = Schemas['ListenSegment'];
export type SegmentListened = Schemas['SegmentListened'];
export type TriggeredIntervention = Schemas['TriggeredIntervention'];
export type ReadingSessionClosed = Schemas['ReadingSessionClosed'];
export type ReadingHistory = Schemas['ReadingHistory'];
export type PastReadingSession = Schemas['PastReadingSession'];
/** The server listens on its microphone: the app only says which served item it is for. */
export type ListenBody = Schemas['ListenBody'];
export type ListenResult = Schemas['ListenOut'];
export type MicCheckResult = Schemas['MicCheckOut'];
export type TapBody = Pick<
  Schemas['ResponseBody'],
  'item_id' | 'target' | 'attempt_no' | 'chosen_option' | 'response_time_ms'
>;

/** The server listens for up to a whole passage, then runs the speech models
 * (LISTEN_TIMEOUT_S); the app waits that long plus an ordinary request's time. */
export const LISTEN_TIMEOUT_MS = LISTEN_TIMEOUT_S * 1000 + REQUEST_TIMEOUT_MS;

export type ApiErrorCode =
  | 'assessment_done'
  | 'session_finished'
  | 'session_in_progress' // details.session_id is the open session
  | 'config_changed'
  | 'content_exhausted'
  | 'item_not_served'
  | 'mic_check_not_due' // the server is past the mic check step
  | 'speech_unavailable' // the server's speech worker is not running or not ready
  | 'microphone_busy' // the server's microphone is recording for another request
  | 'not_a_speech_item' // listen asked for a tapped item, or a spoken one sent as a tap
  | 'analysis_rejected' // the speech worker's answer could not be used; nothing stored
  | 'session_not_in_progress' // a reading session that is already closed
  | 'recording_too_long' // a reading: nothing was stored, read it again
  | 'not_wav'
  | 'analysis_failed'
  | 'network_error' // the server could not be reached
  | 'timeout' // no answer in time
  | 'http_error' // an error reply without a code
  | (string & {}); // any other code the backend sends

export class ApiError extends Error {
  constructor(
    /** HTTP status; 0 when there was no reply. */
    readonly status: number,
    readonly code: ApiErrorCode,
    message: string,
    /** The whole error object, for extra fields such as served_item_id. */
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

function toApiError(status: number, body: unknown): ApiError {
  // FastAPI wraps errors as {detail: ...}; a bare {code, message} is accepted too.
  const detail = (body as { detail?: unknown } | null)?.detail ?? body;
  const fields = (typeof detail === 'object' && detail ? detail : {}) as Record<string, unknown>;
  const code = typeof fields.code === 'string' ? fields.code : 'http_error';
  const text = typeof detail === 'string' ? detail : fields.message;
  return new ApiError(status, code, typeof text === 'string' ? text : `HTTP ${status}`, fields);
}

/** GET without a body, POST with one (null: a POST that sends nothing). */
async function request<T>(path: string, body?: object | null, timeoutMs = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const send = FAKE_API ? fakeFetch : fetch;
    const response = await send(`${API_URL}${path}`, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    // An error page that is not JSON still has a status worth reporting.
    const reply: unknown = await response.json().catch((error) => {
      if (response.ok) throw error;
      return null;
    });
    if (!response.ok) throw toApiError(response.status, reply);
    return reply as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (controller.signal.aborted) throw new ApiError(0, 'timeout', 'The server took too long.');
    throw new ApiError(0, 'network_error', 'Cannot reach the server.');
  } finally {
    clearTimeout(timer);
  }
}

// --- Assessment --------------------------------------------------------------------------------

export const startSession = (childId: number) =>
  request<SessionStarted>('/sessions', { child_id: childId });

export const getNextItem = (sessionId: number) => request<Step>(`/sessions/${sessionId}/next-item`);

export const micCheck = (sessionId: number) =>
  request<MicCheckResult>(`/sessions/${sessionId}/mic-check`, null, LISTEN_TIMEOUT_MS);

export const listen = (sessionId: number, body: ListenBody) =>
  request<ListenResult>(`/sessions/${sessionId}/listen`, body, LISTEN_TIMEOUT_MS);

export const submitTap = (sessionId: number, body: TapBody) =>
  request<ResponseStored>(`/sessions/${sessionId}/responses`, body);

export const finish = (sessionId: number) =>
  request<SessionResult>(`/sessions/${sessionId}/finish`, null);

export const getResult = (sessionId: number) =>
  request<SessionResult>(`/sessions/${sessionId}/result`);

// --- Children and reading ----------------------------------------------------------------------

export const listChildren = () => request<Child[]>('/children');

export const createChild = (child: NewChild) => request<Child>('/children', child);

export const getChild = (childId: number) => request<ChildDetail>(`/children/${childId}`);

export const getLearnerProfile = (childId: number) =>
  request<LearnerProfile>(`/children/${childId}/learner-profile`);

export const startReadingSession = (childId: number) =>
  request<ReadingSessionStarted>('/reading-sessions', { child_id: childId });

/**
 * A passage's word phones take the server seconds to look up the first time (up to about 25 s for
 * the longest story; it warms them all in the background at startup, after which this is quick).
 */
export const PASSAGE_TIMEOUT_MS = 60_000;

export const getReadingPassage = (readingSessionId: number) =>
  request<ReadingPassage>(
    `/reading-sessions/${readingSessionId}/passage`,
    undefined,
    PASSAGE_TIMEOUT_MS,
  );

/**
 * One sentence as the child read it (recorded on the device, then sent). Same segment_id again:
 * the stored result, not analysed twice. Waits as long as an assessment listen (LISTEN_TIMEOUT_MS).
 */
export const listenSegment = (readingSessionId: number, body: ListenSegmentBody) =>
  request<SegmentListened>(
    `/reading-sessions/${readingSessionId}/segments/listen`,
    body,
    LISTEN_TIMEOUT_MS,
  );

/** The child's reading sessions, newest first (for grown-ups). */
export const getReadingHistory = (childId: number) =>
  request<ReadingHistory>(`/reading-sessions?child_id=${childId}`);

export const closeReadingSession = (readingSessionId: number) =>
  request<ReadingSessionClosed>(`/reading-sessions/${readingSessionId}/close`, null);
