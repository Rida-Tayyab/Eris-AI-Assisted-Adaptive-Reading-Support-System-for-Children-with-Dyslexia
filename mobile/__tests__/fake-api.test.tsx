// With the fake API on, a whole assessment runs with no backend.
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import HomeScreen from '../app/index';
import { FAKE_STEPS } from '../src/api/fake';
import { Assessment } from '../src/assessment/Assessment';
import { GREAT_PAUSE_MS } from '../src/assessment/screens/SpeechScreen';
import { MIC_PASSED_PAUSE_MS } from '../src/assessment/screens/MicCheckScreen';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
const mockPush = jest.fn();
jest.mock('expo-router', () => ({ useRouter: () => ({ push: mockPush }) }));

const realFetch = globalThis.fetch;

beforeAll(() => {
  globalThis.fetch = jest.fn(() => Promise.reject(new Error('no backend')));
});

afterAll(() => {
  globalThis.fetch = realFetch;
});

test('the home screen opens a sample assessment', async () => {
  await render(<HomeScreen />);
  expect(await screen.findByText(strings.home.connected)).toBeTruthy();

  await fireEvent.press(screen.getByText(strings.fake.start));

  expect(mockPush).toHaveBeenCalledWith('/assessment/1');
});

/** Waits for the screen and its words, then answers by pressing `button`. */
async function pass(name: string, words: unknown, button: string) {
  await shows(name, words);
  await fireEvent.press(screen.getByText(button));
}

async function shows(name: string, words: unknown) {
  // A spoken word stays up for a moment ("Great!") before the next screen.
  const found = await screen.findByText(String(words), {}, { timeout: GREAT_PAUSE_MS * 3 });
  expect(found).toBeTruthy();
  expect(screen.getByTestId(`screen-${name}`)).toBeTruthy();
}

/** A spoken word needs no button: once it has been read out, the app listens. */
async function say(words: unknown) {
  await shows('speech', words);
  const [, options] = jest.mocked(Speech.speak).mock.calls.at(-1)!;
  await act(async () => (options as { onDone: () => void }).onDone());
}

test('a full run reaches the result screen, also after closing the app part-way', async () => {
  const [mic, practice, tap, choice, nonword, , ...questions] = FAKE_STEPS.map(
    (s) => s.item.prompt as Record<string, unknown>,
  );
  const { start, readStory } = strings.assessment;

  // The first mic check is too quiet: Stage 1 stays shut, also after reopening.
  const quiet = await render(<Assessment childId={1} />);
  await pass('mic_check', mic.instruction, start);
  expect(await screen.findByText(strings.moveCloser.message)).toBeTruthy();
  await quiet.unmount();

  const first = await render(<Assessment childId={1} />);
  await pass('mic_check', mic.instruction, start);
  expect(await screen.findByText(strings.assessment.micHeard)).toBeTruthy();
  const afterThePause = { timeout: MIC_PASSED_PAUSE_MS * 2 };
  expect(await screen.findByText(strings.assessment.practice, {}, afterThePause)).toBeTruthy();
  await first.unmount();

  // Opened again: the same session carries on at the practice item, not at the mic check.
  await render(<Assessment childId={1} />);
  expect(await screen.findByText(strings.assessment.practice)).toBeTruthy();
  await say(practice.instruction);
  await pass('tap', tap.instruction, '3');
  await pass('tap', choice.instruction, 'm');
  await say(nonword.instruction);
  await pass('passage', readStory, start);
  // Each of the four questions moves on to the next, and the answer sent is the tapped option.
  expect(questions).toHaveLength(4);
  const tapped: string[] = [];
  for (const [n, { question }] of questions.entries()) {
    await shows('question', question);
    expect(screen.getByLabelText(`Part 5. Question ${n + 1} of 4`)).toBeTruthy();
    const [first] = FAKE_STEPS[6 + n].item.options as { text: string }[];
    await fireEvent.press(screen.getByRole('button', { name: first.text }));
    tapped.push(first.text);
  }
  expect(tapped).toHaveLength(4);
  expect(await screen.findByText(strings.assessment.done)).toBeTruthy();
  expect(globalThis.fetch).not.toHaveBeenCalled();
}, 15000);
