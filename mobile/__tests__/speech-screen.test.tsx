// The listen-and-say screen, run through the real runner against the fake API.
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { fakeFetch, FAKE_STEPS, fakeQuietListens } from '../src/api/fake';
import { Assessment } from '../src/assessment/Assessment';
import { MIC_PASSED_PAUSE_MS } from '../src/assessment/screens/MicCheckScreen';
import { THINKING_AFTER_MS } from '../src/assessment/screens/SpeechScreen';
import { GREAT_PAUSE_MS, POPUP_MIN_MS } from '../src/assessment/screens/useListenFlow';
import { longestReadingMs } from '../src/speech';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('../src/api/fake', () => {
  const actual = jest.requireActual('../src/api/fake');
  return { ...actual, fakeFetch: jest.fn(actual.fakeFetch) };
});
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
jest.mock('expo-router', () => ({ useRouter: () => ({ replace: jest.fn() }) }));

const speak = jest.mocked(Speech.speak);
const api = jest.mocked(fakeFetch);
const realApi = jest.requireActual('../src/api/fake').fakeFetch as typeof fakeFetch;

const PRACTICE = FAKE_STEPS[1];
// The item after the practice word (1B, also said aloud).
const TAP = FAKE_STEPS[2];
const NONWORD = FAKE_STEPS.find(({ item }) => 'nonword' in item.prompt)!;
const { great } = strings.feedback;
const { moveCloser, listening, thinking, speak: speakStrings } = strings;

const listens = () => api.mock.calls.filter(([url]) => url.endsWith('/listen')).length;
const lastSpoken = () => speak.mock.calls.at(-1)![0];
/** The speech engine reports that the latest reading is done. */
const finishReading = () =>
  act(async () => {
    (speak.mock.calls.at(-1)![1] as { onDone: () => void }).onDone();
  });
const wait = (ms: number) => act(() => jest.advanceTimersByTimeAsync(ms));
const isListening = () => screen.queryByLabelText(listening) !== null;
const replayButton = () => screen.queryByRole('button', { name: speakStrings.replay });

/** The next listen stays open until the returned function sends the real reply. */
function holdListen() {
  let release = () => {};
  api.mockImplementationOnce(async (url, init) => {
    await new Promise<void>((resolve) => {
      release = resolve;
    });
    return realApi(url, init);
  });
  return () => act(async () => release());
}

// A new child each time, so the fake API starts a fresh session.
let childId = 100;

/** Opens an assessment and passes the mic check: the practice word is on screen. The fake API's
 * first mic check of a session is too quiet, so there is a popup and a second try, and a passed
 * check shows "We can hear you!" for a moment before the practice word. */
async function openPractice() {
  childId += 1;
  await render(<Assessment childId={childId} />);
  expect(await screen.findByTestId('screen-mic_check')).toBeTruthy();

  await fireEvent.press(screen.getByText(strings.assessment.start));
  expect(await screen.findByText(strings.moveCloser.message)).toBeTruthy();
  await fireEvent.press(screen.getByText(strings.actions.ok));

  await fireEvent.press(screen.getByText(strings.assessment.start));
  expect(await screen.findByText(strings.assessment.micHeard)).toBeTruthy();
  await wait(MIC_PASSED_PAUSE_MS);
  expect(await screen.findByText(strings.assessment.practice)).toBeTruthy();
}

beforeEach(() => {
  jest.useFakeTimers();
  speak.mockClear();
  api.mockClear();
  fakeQuietListens(0);
});

afterEach(() => jest.useRealTimers());

test('shows the word, reads the instruction, then listens by itself', async () => {
  await openPractice();

  expect(screen.getByText('pan')).toBeTruthy();
  expect(lastSpoken()).toBe('Read this word out loud.');
  expect(screen.queryByText(strings.assessment.start)).toBeNull();
  expect(replayButton()).toBeTruthy();
  expect(listens()).toBe(0);
  expect(isListening()).toBe(false);

  const answer = holdListen();
  await finishReading();

  expect(listens()).toBe(1);
  expect(isListening()).toBe(true);
  expect(replayButton()).toBeNull();
  await answer();
});

test('hearing the instruction again holds the microphone back until that is over', async () => {
  await openPractice();

  await fireEvent.press(replayButton()!);
  expect(listens()).toBe(0);

  await finishReading();
  expect(listens()).toBe(1);
});

test('a speech engine that never reports back does not leave the child stuck', async () => {
  await openPractice();

  await wait(longestReadingMs('Read this word out loud.'));

  expect(listens()).toBe(1);
});

test('stored: a neutral "Great!", then the next item', async () => {
  await openPractice();

  await finishReading();
  expect(await screen.findByText(great)).toBeTruthy();
  expect(lastSpoken()).toBe(great);
  expect(screen.getByText('pan')).toBeTruthy();
  expect(isListening()).toBe(false);
  expect(screen.queryByTestId('screen-tap')).toBeNull();

  await wait(GREAT_PAUSE_MS);

  expect(screen.getByTestId('screen-speech')).toBeTruthy();
  expect(screen.getByText(String(TAP.item.prompt.instruction))).toBeTruthy();
  expect(listens()).toBe(1);
});

test('move closer: the popup is read, then it listens again by itself', async () => {
  fakeQuietListens(1);
  await openPractice();

  await finishReading();
  expect(await screen.findByText(moveCloser.message)).toBeTruthy();
  expect(lastSpoken()).toBe(`${moveCloser.title}. ${moveCloser.message}`);

  // Not while the popup is still talking.
  await wait(POPUP_MIN_MS);
  expect(screen.getByText(moveCloser.message)).toBeTruthy();
  expect(listens()).toBe(1);

  const answer = holdListen();
  await finishReading();

  expect(screen.queryByText(moveCloser.message)).toBeNull();
  expect(listens()).toBe(2);
  expect(isListening()).toBe(true);

  await answer();
  expect(screen.getByText(great)).toBeTruthy();
  await wait(GREAT_PAUSE_MS);
  expect(screen.getByTestId('screen-speech')).toBeTruthy();
  expect(listens()).toBe(2);
});

test('a popup that cannot be read still stays up long enough to be seen', async () => {
  fakeQuietListens(1);
  await openPractice();
  await finishReading();
  await finishReading(); // the popup's reading ends at once

  expect(screen.getByText(moveCloser.message)).toBeTruthy();
  expect(listens()).toBe(1);

  await wait(POPUP_MIN_MS);
  expect(listens()).toBe(2);
});

test('"OK" closes the popup and listens again straight away', async () => {
  fakeQuietListens(1);
  await openPractice();
  await finishReading();

  await fireEvent.press(await screen.findByText(strings.actions.ok));

  expect(screen.queryByText(moveCloser.message)).toBeNull();
  expect(listens()).toBe(2);
  await wait(POPUP_MIN_MS * 2);
  expect(listens()).toBe(2);
});

test('a second silence moves on to the next item (the backend marks it)', async () => {
  fakeQuietListens(2);
  await openPractice();
  await finishReading();

  await fireEvent.press(await screen.findByText(strings.actions.ok));

  expect(await screen.findByText(great)).toBeTruthy();
  expect(screen.queryByText(moveCloser.message)).toBeNull();
  await wait(GREAT_PAUSE_MS);
  expect(screen.getByTestId('screen-speech')).toBeTruthy();
  expect(listens()).toBe(2);
});

test('thinking shows only once the microphone must be closed', async () => {
  await openPractice();
  const answer = holdListen();
  await finishReading();

  await wait(THINKING_AFTER_MS - 1);
  expect(isListening()).toBe(true);
  expect(screen.queryByLabelText(thinking)).toBeNull();

  await wait(1);
  expect(screen.getByLabelText(thinking)).toBeTruthy();
  expect(isListening()).toBe(false);

  await answer();
  expect(screen.queryByLabelText(thinking)).toBeNull();
  expect(screen.getByText(great)).toBeTruthy();
});

/** Shows one served step on its own, as if an open session were resumed on it. */
async function openStep(step: unknown) {
  api.mockImplementationOnce(
    async () => ({ ok: true, status: 201, json: async () => ({ step }) }) as Response,
  );
  await render(<Assessment childId={1} />);
  expect(await screen.findByTestId('screen-speech')).toBeTruthy();
}

test('blending (1A): the sounds are played and no word is shown', async () => {
  const instruction = 'Listen to the sounds. Then say the word.';
  const sounds = 'mmm... aah... nnn';
  await openStep({
    ...PRACTICE,
    kind: 'item',
    item: { ...PRACTICE.item, task_code: '1A', prompt: { instruction, audio: { tts_text: sounds } } },
  });

  expect(lastSpoken()).toBe(`${instruction} ${sounds}`);
  expect(screen.queryByText(sounds, { exact: false })).toBeNull();
  expect(screen.queryByText(strings.assessment.nonword)).toBeNull();
});

test('a made-up word (2E) comes with a friendly cue, shown and read aloud', async () => {
  await openStep(NONWORD);

  expect(screen.getByText('zib')).toBeTruthy();
  expect(screen.getByText(strings.assessment.nonword)).toBeTruthy();
  expect(lastSpoken()).toBe(`${strings.assessment.nonword} ${NONWORD.item.prompt.instruction}`);
});

test('leaving the screen while the item is being read does not open the microphone', async () => {
  await openPractice();

  await screen.unmount();
  await wait(longestReadingMs('Read this word out loud.'));

  expect(listens()).toBe(0);
});
