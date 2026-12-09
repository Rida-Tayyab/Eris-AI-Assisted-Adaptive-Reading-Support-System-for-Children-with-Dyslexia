import { child_setup, live_mic, reading_speech, stage4 } from '../../backend/assessment_config.json';
import * as api from '../src/api/client';
import { API_URL, REQUEST_TIMEOUT_MS } from '../src/api/config';
import {
  END_SILENCE_S,
  GRADES,
  ITEM_MIC_OPEN_S,
  LISTEN_TIMEOUT_S,
  PASSAGE_MIC_OPEN_S,
  MAX_CHILD_AGE_YEARS,
} from '../src/api/limits';

const fetchMock = jest.fn();
const realFetch = globalThis.fetch;

beforeEach(() => {
  fetchMock.mockReset();
  globalThis.fetch = fetchMock;
});

afterEach(() => jest.useRealTimers());

afterAll(() => {
  globalThis.fetch = realFetch;
});

function reply(status: number, body: unknown) {
  return { ok: status < 300, status, json: async () => body };
}

const spoken = { item_id: 3, target: 'item' as const };
const tap = { item_id: 3, target: 'item' as const, attempt_no: 1, chosen_option: 'm' };
const child = { display_name: 'Sam', birth_date: '2018-05-01', grade: 2, consent_audio: false };
// A reading session's sentence is still sent as audio (the assessment's listen is not).
const wav = { wav_base64: 'AAAA' };
const sentence = { segment_id: 'PASS_001-s01', reference_text: 'The rat sat.', ...wav };

type Case = [string, () => Promise<unknown>, 'GET' | 'POST', string, object | undefined];

test.each<Case>([
  ['startSession', () => api.startSession(7), 'POST', '/sessions', { child_id: 7 }],
  ['getNextItem', () => api.getNextItem(5), 'GET', '/sessions/5/next-item', undefined],
  ['micCheck', () => api.micCheck(5), 'POST', '/sessions/5/mic-check', undefined],
  ['listen', () => api.listen(5, spoken), 'POST', '/sessions/5/listen', spoken],
  ['submitTap', () => api.submitTap(5, tap), 'POST', '/sessions/5/responses', tap],
  ['finish', () => api.finish(5), 'POST', '/sessions/5/finish', undefined],
  ['getResult', () => api.getResult(5), 'GET', '/sessions/5/result', undefined],
  ['listChildren', () => api.listChildren(), 'GET', '/children', undefined],
  ['createChild', () => api.createChild(child), 'POST', '/children', child],
  ['getChild', () => api.getChild(7), 'GET', '/children/7', undefined],
  ['getLearnerProfile', () => api.getLearnerProfile(7), 'GET', '/children/7/learner-profile', undefined],
  [
    'startReadingSession',
    () => api.startReadingSession(7),
    'POST',
    '/reading-sessions',
    { child_id: 7 },
  ],
  ['getReadingPassage', () => api.getReadingPassage(4), 'GET', '/reading-sessions/4/passage', undefined],
  [
    'listenSegment',
    () => api.listenSegment(4, sentence),
    'POST',
    '/reading-sessions/4/segments/listen',
    sentence,
  ],
  ['closeReadingSession', () => api.closeReadingSession(4), 'POST', '/reading-sessions/4/close', undefined],
])('%s calls its route and returns the reply', async (_name, call, method, path, body) => {
  fetchMock.mockResolvedValue(reply(200, { some: 'reply' }));

  await expect(call()).resolves.toEqual({ some: 'reply' });

  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe(`${API_URL}${path}`);
  expect(init.method).toBe(method);
  expect(init.body && JSON.parse(init.body)).toEqual(body);
});

// Every function goes through the same request(), so each error is checked once.
test.each([
  [409, 'assessment_done'],
  [409, 'item_not_served'],
  [503, 'speech_unavailable'],
])('%i %s becomes an ApiError', async (status, code) => {
  const detail = { code, message: 'why', served_item_id: 4 };
  fetchMock.mockResolvedValue(reply(status, { detail }));

  const error = await api.getNextItem(1).catch((e) => e);

  expect(error).toBeInstanceOf(api.ApiError);
  expect(error).toMatchObject({ status, code, message: 'why', details: detail });
});

test.each([
  ['a bare {code, message}', { code: 'item_not_served', message: 'why' }, 'item_not_served', 'why'],
  ['a text detail', { detail: 'Child not found.' }, 'http_error', 'Child not found.'],
])('reads %s', async (_case, body, code, message) => {
  fetchMock.mockResolvedValue(reply(409, body));

  await expect(api.listChildren()).rejects.toMatchObject({ code, message });
});

test('an error page that is not JSON keeps its status', async () => {
  fetchMock.mockResolvedValue({ ok: false, status: 502, json: () => Promise.reject(new Error()) });

  await expect(api.listChildren()).rejects.toMatchObject({ status: 502, code: 'http_error' });
});

test('a failed connection is a network_error', async () => {
  fetchMock.mockRejectedValue(new TypeError('Network request failed'));

  await expect(api.listChildren()).rejects.toMatchObject({ status: 0, code: 'network_error' });
});

test('listen waits for the server to record and score, other calls do not', async () => {
  // LISTEN_TIMEOUT_S is the server's own longest listen (backend client.listen_timeout_s).
  expect(api.LISTEN_TIMEOUT_MS).toBe(LISTEN_TIMEOUT_S * 1000 + REQUEST_TIMEOUT_MS);

  jest.useFakeTimers();
  fetchMock.mockImplementation(
    (_url, { signal }) =>
      new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new Error()))),
  );
  const slow = jest.fn();
  const slowReading = jest.fn();
  const quick = jest.fn();
  api.listen(1, spoken).catch(slow);
  api.listenSegment(1, sentence).catch(slowReading);
  api.getNextItem(1).catch(quick);

  await jest.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
  expect(quick).toHaveBeenCalledWith(expect.objectContaining({ code: 'timeout' }));
  expect(slow).not.toHaveBeenCalled();
  expect(slowReading).not.toHaveBeenCalled();

  await jest.advanceTimersByTimeAsync(api.LISTEN_TIMEOUT_MS);
  expect(slow).toHaveBeenCalledWith(expect.objectContaining({ code: 'timeout' }));
  expect(slowReading).toHaveBeenCalledWith(expect.objectContaining({ code: 'timeout' }));
});

test('the listening times are the ones in the backend config', () => {
  // Fails when limits.ts is stale: run `npm run gen:api`.
  const { no_speech_timeout_s, max_item_s, max_passage_s, passage_end_silence_s } = live_mic;
  expect(ITEM_MIC_OPEN_S).toBe(no_speech_timeout_s + max_item_s);
  expect(PASSAGE_MIC_OPEN_S).toBe(no_speech_timeout_s + max_passage_s + passage_end_silence_s);
  expect(LISTEN_TIMEOUT_S).toBe(
    no_speech_timeout_s + max_passage_s + passage_end_silence_s + reading_speech.worker_timeout_s,
  );
});

test('the passage waits for the server to look its phones up, other calls do not', async () => {
  jest.useFakeTimers();
  fetchMock.mockImplementation(
    (_url, { signal }) =>
      new Promise((_resolve, reject) => signal.addEventListener('abort', () => reject(new Error()))),
  );
  const passage = jest.fn();
  const quick = jest.fn();
  api.getReadingPassage(1).catch(passage);
  api.getNextItem(1).catch(quick);

  await jest.advanceTimersByTimeAsync(REQUEST_TIMEOUT_MS);
  expect(quick).toHaveBeenCalledWith(expect.objectContaining({ code: 'timeout' }));
  expect(passage).not.toHaveBeenCalled();

  await jest.advanceTimersByTimeAsync(api.PASSAGE_TIMEOUT_MS);
  expect(passage).toHaveBeenCalledWith(expect.objectContaining({ code: 'timeout' }));
});

test('the grade list, oldest age and closing quiet are the ones in the backend config', () => {
  // Fails when limits.ts is stale: run `npm run gen:api`.
  expect(GRADES.map(String)).toEqual(Object.keys(stage4.wpm_benchmark_by_grade));
  expect(MAX_CHILD_AGE_YEARS).toBe(child_setup.max_age_years);
  expect(END_SILENCE_S).toBe(reading_speech.end_silence_s);
});
