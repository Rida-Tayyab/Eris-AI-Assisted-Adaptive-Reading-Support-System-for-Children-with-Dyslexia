// The grown-ups' reading history (RS-3), on the real routes and the fake API.
import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import * as api from '../src/api/client';
import { FAKE_PASSAGE } from '../src/api/fake';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
// The routes include the root layout, which loads the fonts. Jest cannot load them.
jest.mock('expo-font', () => ({ useFonts: () => [true, null] }));
jest.mock('@react-native-community/datetimepicker', () => jest.requireActual('react-native').View);
jest.mock('@react-native-picker/picker', () => {
  const { View } = jest.requireActual('react-native');
  return { Picker: Object.assign(View.bind(null), { Item: () => null }) };
});

const { history } = strings;
const words = FAKE_PASSAGE.sentences
  .flatMap((sentence) => sentence.tokens)
  .filter((token) => token.word_index !== null).length;

afterEach(() => jest.restoreAllMocks());

test('the history is one step past the results button, and starts empty', async () => {
  const app = await renderRouter('app', { initialUrl: '/result/2' });
  // The child's page has no way to the history itself.
  expect(screen.queryByRole('button', { name: history.open })).toBeNull();
  const gate = await screen.findByRole('button', { name: strings.grownUps.open });

  expect(app.getPathname()).toBe('/result/2');
  await fireEvent.press(gate);
  await fireEvent.press(await screen.findByRole('button', { name: history.open }));

  expect(await screen.findByText(history.empty)).toBeTruthy();
  expect(app.getPathname()).toBe('/history/2');
});

test('a finished reading is in the list when the page is opened again', async () => {
  const { reading_session_id: id } = await api.startReadingSession(2);
  for (const sentence of FAKE_PASSAGE.sentences) {
    await api.listenSegment(id, {
      segment_id: sentence.segment_id,
      reference_text: sentence.text,
      wav_base64: 'UklGRg==',
    });
  }
  await api.closeReadingSession(id);

  await renderRouter('app', { initialUrl: '/history/2' });

  expect(await screen.findByText(FAKE_PASSAGE.title)).toBeTruthy();
  expect(screen.getByText(history.words(words - 1, words))).toBeTruthy();
  const sentences = FAKE_PASSAGE.sentences.length;
  expect(screen.getByText(history.sentences(sentences, sentences))).toBeTruthy();
  expect(screen.getByText(history.help(2))).toBeTruthy();
  expect(screen.queryByText(history.unfinished)).toBeNull();
});

test("another child's list does not show it", async () => {
  await renderRouter('app', { initialUrl: '/history/1' });

  expect(await screen.findByText(history.empty)).toBeTruthy();
});

test('a session left part way, with words that could not be counted, says so', async () => {
  jest.spyOn(api, 'getReadingHistory').mockResolvedValue({
    child_id: 2,
    sessions: [
      {
        reading_session_id: 7,
        status: 'in_progress',
        started_at: '2026-12-08T09:30:00Z',
        ended_at: null,
        passage_title: null,
        sentences_read: 1,
        sentences_total: 0,
        words_read: 0,
        words_as_written: 0,
        interventions_shown: 0,
      },
    ],
  });

  await renderRouter('app', { initialUrl: '/history/2' });

  expect(await screen.findByText(history.unfinished)).toBeTruthy();
  expect(screen.getByText(history.story)).toBeTruthy();
  expect(screen.getByText(history.noWords)).toBeTruthy();
  expect(screen.getByText(history.sentences(1, 0))).toBeTruthy();
});

test('when the list cannot be fetched, it can be tried again', async () => {
  const fetched = jest
    .spyOn(api, 'getReadingHistory')
    .mockRejectedValueOnce(new api.ApiError(0, 'network_error', 'Cannot reach the server.'))
    .mockResolvedValueOnce({ child_id: 2, sessions: [] });

  await renderRouter('app', { initialUrl: '/history/2' });
  expect(await screen.findByText(history.problem)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: strings.actions.retry }));

  expect(await screen.findByText(history.empty)).toBeTruthy();
  expect(fetched).toHaveBeenCalledTimes(2);
});

test('a reply to a request made before leaving the page is dropped', async () => {
  let answerLate: (reply: Awaited<ReturnType<typeof api.getReadingHistory>>) => void = () => {};
  jest
    .spyOn(api, 'getReadingHistory')
    .mockImplementationOnce(() => new Promise((resolve) => (answerLate = resolve)))
    .mockResolvedValue({ child_id: 2, sessions: [] });
  await renderRouter('app', { initialUrl: '/history/2' });

  await act(async () => router.push('/result/2'));
  await act(async () => router.back());
  expect(await screen.findByText(history.empty)).toBeTruthy();
  await act(async () =>
    answerLate({
      child_id: 2,
      sessions: [
        {
          reading_session_id: 9,
          status: 'closed',
          started_at: '2026-12-08T09:30:00Z',
          ended_at: '2026-12-08T09:40:00Z',
          passage_title: 'An older answer',
          sentences_read: 1,
          sentences_total: 1,
          words_read: 4,
          words_as_written: 4,
          interventions_shown: 0,
        },
      ],
    }),
  );

  expect(screen.queryByText('An older answer')).toBeNull();
  expect(screen.getByText(history.empty)).toBeTruthy();
});

test('a percentage is rounded down, so 100% means every word', () => {
  expect(history.words(199, 200)).toContain('(99%)');
});
