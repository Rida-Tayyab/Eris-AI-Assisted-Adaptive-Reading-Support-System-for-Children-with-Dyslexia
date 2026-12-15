// A tapped item shows the options it was sent, sends the right chosen_option, then shows the next
// item. And the two Stage 1 items said aloud (1B, 1C). No Stage 1 item is tapped any more.
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';
import { StyleSheet } from 'react-native';

import type { Step } from '../src/api/client';
import { Assessment } from '../src/assessment/Assessment';
import { GREAT_PAUSE_MS } from '../src/assessment/screens/useListenFlow';
import { minimumSize } from '../src/theme/tokens';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));

const fetchMock = jest.fn();
const realFetch = globalThis.fetch;

beforeEach(() => {
  fetchMock.mockReset();
  jest.mocked(Speech.speak).mockReset();
  globalThis.fetch = fetchMock;
});

afterAll(() => {
  globalThis.fetch = realFetch;
});

type Item = NonNullable<Step['item']>;

function itemStep(
  item_id: number,
  task_code: string,
  prompt: Item['prompt'],
  options: Item['options'],
): Step {
  const item: Item = {
    item_id,
    target: 'item',
    task_code,
    stage_no: 1,
    response_type: task_code === '1C' ? 'choice' : 'tap',
    attempt_no: 1,
    prompt,
    options,
  };
  return { session_id: 5, kind: 'item', item, progress: null };
}

const NEXT = itemStep(99, 'TAP', { instruction: 'The next one.' }, ['p', 'q']);

/** Starts an assessment on `step`; an answer is followed by NEXT. */
async function open(step: Step, screenName = 'tap') {
  const reply = (body: unknown) => ({ ok: true, status: 200, json: async () => body });
  fetchMock.mockImplementation(async (url: string) => {
    if (url.endsWith('/sessions')) return reply({ session_id: 5, step });
    if (url.endsWith('/next-item')) return reply(NEXT);
    return reply({ response_id: 1, status: 'scored', duplicate: false });
  });
  await render(<Assessment childId={1} />);
  await screen.findByTestId(`screen-${screenName}`);
}

const styleOf = (element: { props: { style?: unknown } }) => {
  const style = element.props.style;
  return StyleSheet.flatten(typeof style === 'function' ? style({ pressed: false }) : style);
};

/** Every option is a tile of at least 64 and, for letters, in type of at least 32. */
function expectBigTiles(options: string[], letters = true) {
  for (const option of options) {
    const tile = styleOf(screen.getByRole('button', { name: option }));
    expect(tile.minWidth).toBeGreaterThanOrEqual(minimumSize.touchTarget);
    expect(tile.minHeight).toBeGreaterThanOrEqual(minimumSize.touchTarget);
    if (letters) {
      expect(styleOf(screen.getByText(option)).fontSize).toBeGreaterThanOrEqual(minimumSize.letter);
    }
  }
}

async function pickAndExpectNext(option: string, item_id: number) {
  await fireEvent.press(screen.getByRole('button', { name: option }));
  expect(await screen.findByText('The next one.')).toBeTruthy();
  const sent = fetchMock.mock.calls
    .filter(([url]) => String(url).endsWith('/sessions/5/responses'))
    .map(([, init]) => JSON.parse(init.body));
  expect(sent).toEqual([{ item_id, target: 'item', attempt_no: 1, chosen_option: option }]);
}

test('a tapped item shows its options as big tiles and sends the tapped one', async () => {
  await open(itemStep(7, 'TAP', { instruction: 'Tap one.', word: 'cat' }, ['sh', 'ch', 'th']));

  expect(screen.getByText('cat')).toBeTruthy();
  expectBigTiles(['sh', 'ch', 'th']);

  await pickAndExpectNext('sh', 7);
});

/** An item the child says aloud: the screen shows what to say and the server listens. */
async function expectListened(step: Step, shown: string) {
  const spoken = { ...step, item: { ...step.item!, response_type: 'speech' as const } };
  await open(spoken, 'speech');

  expect(styleOf(screen.getByText(shown)).fontSize).toBeGreaterThanOrEqual(minimumSize.letter);
  expect(screen.getByText(String(step.item!.prompt.instruction))).toBeTruthy();
  // Once the item has been read out, the app listens by itself.
  const [, options] = jest.mocked(Speech.speak).mock.calls.at(-1)!;
  await act(async () => (options as { onDone: () => void }).onDone());

  // A stored answer shows "Great!" for a moment first.
  expect(await screen.findByText('The next one.', {}, { timeout: GREAT_PAUSE_MS * 3 })).toBeTruthy();
  const [, init] = fetchMock.mock.calls.find(([url]) => String(url).endsWith('/sessions/5/listen'))!;
  const { item_id, target } = step.item!;
  expect(JSON.parse(init.body)).toEqual({ item_id, target });
}

test('1B said aloud shows the word large with its instruction, then listens', async () => {
  const prompt = { instruction: 'Say the sounds in the word.', word: 'cat' };
  await expectListened(itemStep(2, '1B', prompt, null), 'cat');
});

test('1C said aloud shows the letters large, then listens', async () => {
  const prompt = { instruction: 'What sound does this letter make?', grapheme: 'sh' };
  await expectListened(itemStep(3, '1C', prompt, null), 'sh');
});
