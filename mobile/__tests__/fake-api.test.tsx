// With the fake API on, a whole assessment runs with no backend.
import { fireEvent, render, screen } from '@testing-library/react-native';

import HomeScreen from '../app/index';
import { FAKE_STEPS } from '../src/api/fake';
import { Assessment } from '../src/assessment/Assessment';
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
  expect(await screen.findByText(String(words))).toBeTruthy();
  expect(screen.getByTestId(`screen-${name}`)).toBeTruthy();
  await fireEvent.press(screen.getByText(button));
}

test('a full run reaches the result screen, also after closing the app part-way', async () => {
  const [mic, practice, tap, choice, nonword, , question] = FAKE_STEPS.map(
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
  await pass('speech', practice.instruction, start);
  await pass('tap', tap.instruction, '3');
  await pass('tap', choice.instruction, 'm');
  await pass('speech', nonword.instruction, start);
  await pass('passage', readStory, start);
  await pass('question', question.question, 'On a log');
  expect(await screen.findByText(strings.assessment.done)).toBeTruthy();
  expect(globalThis.fetch).not.toHaveBeenCalled();
});
