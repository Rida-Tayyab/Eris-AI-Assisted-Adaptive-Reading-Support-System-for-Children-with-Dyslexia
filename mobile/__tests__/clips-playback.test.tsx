// 1A: with clips (a platform that plays them), the recorded sounds are played after the instruction
// and the microphone opens only after the last clip. With letter tiles (config 1.15.0) nothing
// is played.
import { act, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { fakeFetch, FAKE_STEPS } from '../src/api/fake';
import { API_URL } from '../src/api/config';
import { Assessment } from '../src/assessment/Assessment';
import { playClips } from '../src/clips';
import { isReadingAloud, readAloud } from '../src/speech';

jest.mock('../src/clips', () => ({
  canPlayClips: true,
  CLIP_GAP_MS: 500,
  playClips: jest.fn(() => jest.fn()),
}));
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
const play = jest.mocked(playClips);
const api = jest.mocked(fakeFetch);
const listens = () => api.mock.calls.filter(([url]) => String(url).endsWith('/listen')).length;

/** The speech engine reports that the latest reading is done. */
const finishWords = () =>
  act(async () => {
    (speak.mock.calls.at(-1)![1] as { onDone: () => void }).onDone();
  });
/** The clip player reports that the last clip is over. */
const finishClips = () =>
  act(async () => {
    (play.mock.calls.at(-1)![1] as () => void)();
  });

beforeEach(() => {
  jest.useFakeTimers();
  speak.mockReset();
  play.mockClear();
  api.mockClear();
});
afterEach(() => jest.useRealTimers());

test('the clips play after the words, and the reading lasts until they end', async () => {
  const end = jest.fn();
  readAloud('Listen.', end, { clips: ['m.wav', 'a.wav'] });

  expect(play).not.toHaveBeenCalled();
  await finishWords();
  expect(play.mock.calls[0][0]).toEqual(['m.wav', 'a.wav']);
  expect(isReadingAloud()).toBe(true);
  expect(end).not.toHaveBeenCalled();

  await finishClips();
  expect(isReadingAloud()).toBe(false);
  expect(end).toHaveBeenCalledTimes(1);
});

test('stopping the reading stops its clips', async () => {
  const stopClips = jest.fn();
  play.mockReturnValueOnce(stopClips);
  const stop = readAloud('Listen.', undefined, { clips: ['m.wav'] });

  await finishWords();
  stop();

  expect(stopClips).toHaveBeenCalled();
  expect(isReadingAloud()).toBe(false);
});

test('a voice that fails still plays the clips', async () => {
  readAloud('Listen.', undefined, { clips: ['m.wav'] });
  await act(async () => {
    (speak.mock.calls.at(-1)![1] as { onError: () => void }).onError();
  });

  expect(play).toHaveBeenCalledTimes(1);
  await finishClips();
});

test('1A: only the instruction is read, the clips are played, then the app listens', async () => {
  const instruction = 'Listen to the sounds. Then say the word.';
  const step = {
    ...FAKE_STEPS[1],
    kind: 'item',
    item: {
      ...FAKE_STEPS[1].item,
      task_code: '1A',
      prompt: {
        instruction,
        audio: { tts_text: 'mmm... aah... nnn', clips: ['/item-sounds/m.wav', '/item-sounds/a.wav'] },
      },
    },
  };
  api.mockImplementationOnce(
    async () => ({ ok: true, status: 201, json: async () => ({ step }) }) as Response,
  );
  await render(<Assessment childId={1} />);
  expect(await screen.findByTestId('screen-speech')).toBeTruthy();

  expect(speak.mock.calls.at(-1)![0]).toBe(instruction); // no garbled "mmm... aah... nnn"
  await finishWords();
  expect(play.mock.calls.at(-1)![0]).toEqual([
    `${API_URL}/item-sounds/m.wav`,
    `${API_URL}/item-sounds/a.wav`,
  ]);
  await act(() => jest.advanceTimersByTimeAsync(5000));
  expect(listens()).toBe(0); // the microphone stays closed while the clips play

  await finishClips();
  await act(() => jest.advanceTimersByTimeAsync(0));
  expect(listens()).toBe(1);
});

test('1A with letter tiles: the sounds are shown, nothing is played, then it listens', async () => {
  const instruction = 'Look at the sounds. Then say the word.';
  const step = {
    ...FAKE_STEPS[1],
    kind: 'item',
    item: {
      ...FAKE_STEPS[1].item,
      task_code: '1A',
      prompt: { instruction, sounds: ['m', 'a', 'n'] },
    },
  };
  api.mockImplementationOnce(
    async () => ({ ok: true, status: 201, json: async () => ({ step }) }) as Response,
  );
  await render(<Assessment childId={1} />);
  expect(await screen.findByTestId('screen-speech')).toBeTruthy();

  const tiles = screen.getAllByTestId('letter-tile');
  expect(tiles).toHaveLength(3);
  for (const sound of ['/m/', '/a/', '/n/']) expect(screen.getByText(sound)).toBeTruthy();
  expect(speak.mock.calls.at(-1)![0]).toBe(instruction); // the sounds are not read out

  await finishWords();
  await act(() => jest.advanceTimersByTimeAsync(0));
  expect(play).not.toHaveBeenCalled();
  expect(listens()).toBe(1);
});
