// The passage screen (Stages 3 and 4), run through the real runner against a scripted API.
import { act, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { fakeFetch, FAKE_STEPS } from '../src/api/fake';
import { Assessment } from '../src/assessment/Assessment';
import { PASSAGE_THINKING_AFTER_MS } from '../src/assessment/screens/PassageScreen';
import { GREAT_PAUSE_MS, POPUP_MIN_MS } from '../src/assessment/screens/useListenFlow';
import { longestReadingMs } from '../src/speech';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('../src/api/fake', () => {
  const actual = jest.requireActual('../src/api/fake');
  return { ...actual, fakeFetch: jest.fn() };
});
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
jest.mock('expo-router', () => ({ useRouter: () => ({ replace: jest.fn() }) }));

// Some tests move the fake clock by the whole time the microphone may stay open (over two
// minutes). That is a few seconds of work, so the default 5 s limit is too tight when many
// suites run at once.
jest.setTimeout(30_000);

const speak = jest.mocked(Speech.speak);
const api = jest.mocked(fakeFetch);

// Found by what they hold, not by position: the fake steps have grown before.
const PASSAGE = FAKE_STEPS.find(({ item }) => 'title' in item.prompt)!;
const QUESTION = FAKE_STEPS.find(({ item }) => 'question' in item.prompt)!;
const { title, text } = PASSAGE.item.prompt as { title: string; text: string };
const { wellDone } = strings.feedback;
const { moveCloser, listening, thinking, speak: speakStrings } = strings;
const { readyToRead } = strings.assessment;

const json = (body: unknown, status = 200) =>
  ({ ok: status < 300, status, json: async () => body }) as Response;
const stored = (next: unknown) => json({ status: 'stored', response_id: 1, duplicate: false, next });
const nothingHeard = () => json({ status: 'move_closer', response_id: null, duplicate: false, next: null });
const FINISHED = { session_id: 1, kind: 'finished', item: null, progress: null };

/** What the server says to each listen, in turn; a listen waits until `release()` lets it answer. */
function serve(step: unknown, ...answers: Response[]) {
  let release = () => {};
  api.mockImplementation(async (url) => {
    if (url.endsWith('/listen')) {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      return answers.shift() ?? stored(QUESTION);
    }
    if (url.endsWith('/finish')) return json({ session_id: 1, status: 'finished' });
    return json({ session_id: 1, child_id: 1, status: 'in_progress', step }, 201);
  });
  return () => act(async () => release());
}

const listens = () => api.mock.calls.filter(([url]) => url.endsWith('/listen')).length;
const lastSpoken = () => speak.mock.calls.at(-1)![0];
const finishReading = () =>
  act(async () => {
    (speak.mock.calls.at(-1)![1] as { onDone: () => void }).onDone();
  });
const wait = (ms: number) => act(() => jest.advanceTimersByTimeAsync(ms));
const isListening = () => screen.queryByLabelText(listening) !== null;
const replayButton = () => screen.queryByRole('button', { name: speakStrings.replay });

type Json = { type?: string; children?: unknown } | string | null | Json[];

/** The first node of this host type in a rendered tree. */
function findNode(node: unknown, type: string): unknown {
  if (!node || typeof node === 'string') return null;
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = findNode(child, type);
      if (found) return found;
    }
    return null;
  }
  const { type: own, children } = node as Exclude<Json, string | null | Json[]>;
  return own === type ? node : findNode(children, type);
}

async function open() {
  await render(<Assessment childId={1} />);
  expect(await screen.findByTestId('screen-passage')).toBeTruthy();
}

beforeEach(() => {
  jest.useFakeTimers();
  speak.mockClear();
  api.mockReset();
});

afterEach(() => jest.useRealTimers());

test('shows the title and the story, reads only the instruction, then listens by itself', async () => {
  const answer = serve(PASSAGE);
  await open();

  expect(screen.getByText(title)).toBeTruthy();
  expect(screen.getByText(text)).toBeTruthy();
  expect(lastSpoken()).toBe(readyToRead);
  expect(screen.queryByText(strings.assessment.start)).toBeNull();
  expect(replayButton()).toBeTruthy();
  expect(listens()).toBe(0);
  expect(isListening()).toBe(false);

  await finishReading();

  expect(listens()).toBe(1);
  expect(isListening()).toBe(true);
  // The story stays where it is, and the microphone is not talked into.
  expect(screen.getByText(text)).toBeTruthy();
  expect(replayButton()).toBeNull();
  await answer();
});

test('nothing on the page follows the voice or says how the reading went', async () => {
  const answer = serve(PASSAGE);
  await open();
  await finishReading();

  expect(screen.queryByTestId('word-highlighted')).toBeNull();
  expect(screen.queryByLabelText(thinking)).toBeNull();
  expect(screen.queryByText(wellDone)).toBeNull();
  await answer();
});

test('stored: "Well done!", then the questions', async () => {
  const answer = serve(PASSAGE, stored(QUESTION));
  await open();
  await finishReading();
  await answer();

  expect(screen.getByText(wellDone)).toBeTruthy();
  expect(lastSpoken()).toBe(wellDone);
  expect(isListening()).toBe(false);
  expect(screen.queryByTestId('screen-question')).toBeNull();

  await wait(GREAT_PAUSE_MS);

  expect(screen.getByTestId('screen-question')).toBeTruthy();
  expect(screen.getByText(String(QUESTION.item.prompt.question))).toBeTruthy();
  expect(listens()).toBe(1);
});

test('stored, with no questions after it: "Well done!", then the result', async () => {
  const answer = serve(PASSAGE, stored(FINISHED));
  await open();
  await finishReading();
  await answer();
  expect(screen.getByText(wellDone)).toBeTruthy();

  await wait(GREAT_PAUSE_MS);

  expect(await screen.findByText(strings.assessment.done)).toBeTruthy();
});

test('move closer: the popup is read, then it listens again by itself', async () => {
  const answer = serve(PASSAGE, nothingHeard(), stored(QUESTION));
  await open();
  await finishReading();
  await answer();

  expect(screen.getByText(moveCloser.message)).toBeTruthy();
  expect(lastSpoken()).toBe(`${moveCloser.title}. ${moveCloser.message}`);
  // Not while the popup is still talking.
  await wait(POPUP_MIN_MS);
  expect(screen.getByText(moveCloser.message)).toBeTruthy();
  expect(listens()).toBe(1);

  await finishReading();

  expect(screen.queryByText(moveCloser.message)).toBeNull();
  expect(listens()).toBe(2);
  expect(isListening()).toBe(true);
  // Nothing was stored, so nothing is said about the reading yet.
  expect(screen.queryByText(wellDone)).toBeNull();
  expect(screen.getByText(text)).toBeTruthy();

  await answer(); // the second listen is answered through the same gate

  expect(screen.getByText(wellDone)).toBeTruthy();
  await wait(GREAT_PAUSE_MS);
  expect(screen.getByTestId('screen-question')).toBeTruthy();
  expect(listens()).toBe(2);
});

test('thinking shows only once the microphone must be closed', async () => {
  const answer = serve(PASSAGE);
  await open();
  await finishReading();

  await wait(PASSAGE_THINKING_AFTER_MS - 1);
  expect(isListening()).toBe(true);
  expect(screen.queryByLabelText(thinking)).toBeNull();

  await wait(1);
  expect(screen.getByLabelText(thinking)).toBeTruthy();
  expect(isListening()).toBe(false);

  await answer();
  expect(screen.queryByLabelText(thinking)).toBeNull();
  expect(screen.getByText(wellDone)).toBeTruthy();
});

test('a speech engine that never reports back does not leave the child stuck', async () => {
  const answer = serve(PASSAGE);
  await open();

  await wait(longestReadingMs(readyToRead));

  expect(listens()).toBe(1);
  await answer();
});

test('leaving the screen while the instruction is read does not open the microphone', async () => {
  serve(PASSAGE);
  await open();

  await screen.unmount();
  await wait(longestReadingMs(readyToRead));

  expect(listens()).toBe(0);
});

test('a long story scrolls, whole and in its own words', async () => {
  const long = Array.from({ length: 60 }, (_, i) => `Sentence number ${i + 1} of the story.`).join(' ');
  const step = { ...PASSAGE, item: { ...PASSAGE.item, prompt: { title, text: long } } };
  serve(step);
  await open();

  // The whole story sits inside the screen's scroll view, so nothing is cut off.
  const scroller = findNode(screen.toJSON(), 'RCTScrollView');
  expect(JSON.stringify(scroller)).toContain(long);
});

test('a picture is shown above the story when the passage has one, and not otherwise', async () => {
  serve(PASSAGE);
  await open();
  expect(screen.queryByTestId('story-picture')).toBeNull();
  await screen.unmount();

  const step = {
    ...PASSAGE,
    item: { ...PASSAGE.item, prompt: { title, text, image_url: '/static/hen.png' } },
  };
  serve(step);
  await open();
  expect(screen.getByTestId('story-picture')).toBeTruthy();
  expect(screen.getByText(text)).toBeTruthy();
});
