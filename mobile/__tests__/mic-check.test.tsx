// The mic check screen, run through the real runner against a scripted server.
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { FAKE_STEPS } from '../src/api/fake';
import { Assessment } from '../src/assessment/Assessment';
import { MIC_PASSED_PAUSE_MS } from '../src/assessment/screens/MicCheckScreen';
import { strings } from '../src/strings';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
jest.mock('expo-router', () => ({ useRouter: () => ({ replace: jest.fn() }) }));
const speak = jest.mocked(Speech.speak);
const stop = jest.mocked(Speech.stop);

const [MIC, PRACTICE] = FAKE_STEPS;
const { start, micHeard, practice } = strings.assessment;

const fetchMock = jest.fn();
const realFetch = globalThis.fetch;

function reply(body: unknown) {
  return { ok: true, status: 200, json: async () => body };
}

// The two replies of POST /sessions/{id}/mic-check (ASM-9).
const PASSED = { status: 'passed', next: PRACTICE };
const TOO_QUIET = { status: 'too_quiet', next: null };

/** The paths called so far, without the host. */
const calls = () => fetchMock.mock.calls.map(([url]) => new URL(url).pathname);
const spoken = () => speak.mock.calls.map(([text]) => text);

/** The next mic check stays open until the returned function sends its reply. */
function holdMicCheck() {
  let send: (body: unknown) => void = () => {};
  fetchMock.mockReturnValueOnce(
    new Promise((resolve) => {
      send = (body) => resolve(reply(body));
    }),
  );
  return (body: unknown) => act(async () => send(body));
}

const wait = (ms: number) => act(() => jest.advanceTimersByTimeAsync(ms));

beforeEach(() => {
  jest.useFakeTimers();
  speak.mockClear();
  stop.mockClear();
  fetchMock.mockReset();
  fetchMock.mockResolvedValueOnce(reply({ step: MIC }));
  globalThis.fetch = fetchMock;
});

afterEach(() => jest.useRealTimers());

afterAll(() => {
  globalThis.fetch = realFetch;
});

async function open() {
  await render(<Assessment childId={1} />);
  expect(await screen.findByTestId('screen-mic_check')).toBeTruthy();
}

test('shows the instruction and reads it aloud', async () => {
  await open();

  expect(screen.getByText(strings.assessment.welcome)).toBeTruthy();
  expect(screen.getByText('Say hello!')).toBeTruthy();
  // The welcome is only shown: the voice says just the instruction.
  expect(spoken().at(-1)).toBe('Say hello!');
  expect(screen.queryByRole('button', { name: strings.speak.replay })).toBeNull(); // not offered for now
});

test('Start stops the read-aloud, calls the mic check and shows that it is listening', async () => {
  await open();
  const answer = holdMicCheck();
  stop.mockClear();

  await fireEvent.press(screen.getByText(start));

  expect(stop).toHaveBeenCalled();
  expect(calls()).toEqual(['/sessions', '/sessions/1/mic-check']);
  expect(screen.getByLabelText(strings.listening)).toBeTruthy();
  expect(screen.queryByText(start)).toBeNull();

  await answer(PASSED);
  expect(screen.queryByLabelText(strings.listening)).toBeNull();
});

test('passed: says it can hear the child, then moves on', async () => {
  await open();
  fetchMock.mockResolvedValueOnce(reply(PASSED));

  await fireEvent.press(screen.getByText(start));

  expect(await screen.findByText(micHeard)).toBeTruthy();
  expect(spoken()).toContain(micHeard);
  expect(screen.queryByText(practice)).toBeNull();

  await wait(MIC_PASSED_PAUSE_MS);

  expect(await screen.findByText(practice)).toBeTruthy();
  // The reply carried the next step: nothing more was asked of the server.
  expect(calls()).toEqual(['/sessions', '/sessions/1/mic-check']);
});

test('too_quiet: shows the popup and allows another try, as often as needed', async () => {
  await open();
  const quiet = reply(TOO_QUIET);
  fetchMock.mockResolvedValueOnce(quiet).mockResolvedValueOnce(quiet);

  for (const attempt of [1, 2]) {
    await fireEvent.press(screen.getByText(start));
    expect(await screen.findByText(strings.moveCloser.message)).toBeTruthy();

    await fireEvent.press(screen.getByText(strings.actions.ok));
    expect(screen.queryByText(strings.moveCloser.message)).toBeNull();
    expect(calls()).toHaveLength(1 + attempt);
  }

  // However long it takes, the assessment does not move on by itself.
  await wait(MIC_PASSED_PAUSE_MS * 10);
  expect(screen.getByTestId('screen-mic_check')).toBeTruthy();
  expect(calls()).not.toContain('/sessions/1/next-item');

  fetchMock.mockResolvedValueOnce(reply(PASSED));
  await fireEvent.press(screen.getByText(start));
  expect(await screen.findByText(micHeard)).toBeTruthy();
  await wait(MIC_PASSED_PAUSE_MS);
  expect(await screen.findByText(practice)).toBeTruthy();
});
