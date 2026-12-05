// The reading screens, on the fake API with a stand-in recorder: a whole story, hands-free, built
// from the UI kit, and nothing on screen says how a sentence was read.
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';
import { StyleSheet } from 'react-native';

import ResultRoute from '../app/result/[childId]';
import * as api from '../src/api/client';
import { API_URL } from '../src/api/config';
import { FAKE_PASSAGE } from '../src/api/fake';
import { startRecording } from '../src/audio/recorder';
import { MicUnavailable, type RecorderOptions } from '../src/audio/types';
import { PACING } from '../src/reading-session/pacing';
import { ReadingSession } from '../src/reading-session/ReadingSession';
import { storyPageSize } from '../src/reading-session/screens/StoryPicture';
import { strings } from '../src/strings';
import { fonts, readingLayout } from '../src/theme/tokens';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
const mockPush = jest.fn();
const mockReplace = jest.fn();
jest.mock('expo-router', () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace, canGoBack: () => false }),
  useLocalSearchParams: () => ({ childId: '2' }),
  Redirect: () => null,
}));
// Short screen timings, so a whole story runs in a moment.
jest.mock('../src/reading-session/pacing', () => {
  const actual = jest.requireActual('../src/reading-session/pacing');
  return { ...actual, PACING: { ...actual.PACING, afterReadingMs: 5 } };
});
jest.mock('../src/audio/recorder', () => ({ startRecording: jest.fn() }));

const speak = jest.mocked(Speech.speak);
const record = jest.mocked(startRecording);

/** The takes the screen opened, newest last. `end()` ends one as the reader's pause would. */
let takes: { options: RecorderOptions; cancelled: boolean; end: () => void }[] = [];

beforeEach(() => {
  PACING.afterReadingMs = 5;
  takes = [];
  mockPush.mockReset();
  mockReplace.mockReset();
  // The app's voice finishes at once.
  speak.mockReset().mockImplementation((_text, options) => options?.onDone?.());
  record.mockReset().mockImplementation(fakeTake);
});

async function fakeTake(options: RecorderOptions = {}) {
  const take = {
    options,
    cancelled: false,
    end: () => options.onAutoStop?.(),
  };
  takes.push(take);
  return {
    stop: async () => 'UklGRg==',
    cancel: () => {
      take.cancelled = true;
    },
  };
}

afterEach(() => jest.restoreAllMocks());

const words = (n: number) => FAKE_PASSAGE.sentences[n - 1].text;
const NOT_SAID = /wrong|incorrect|correct|right|score|fail|✓|✗|✔|❌/i;

/** Waits for sentence `n` to be listened to, then ends the take. */
async function readSentence(n: number) {
  expect(await screen.findByLabelText(words(n))).toBeTruthy();
  expect(await screen.findByText(strings.listening)).toBeTruthy();
  await act(async () => {
    takes.at(-1)!.end();
  });
}

// Three sentences end to end, which can take jest past its 5 s default on a busy machine.
test('a whole story, hands-free, from the first sentence to the end', async () => {
  const listen = jest.spyOn(api, 'listenSegment');
  await render(<ReadingSession sessionId={1} />);

  // Sentence 1: the kit's pieces, and the instruction read aloud once.
  expect(await screen.findByLabelText(words(1))).toBeTruthy();
  expect(screen.getByText(strings.progress.story)).toBeTruthy();
  expect(screen.getByLabelText(`${strings.progress.story}. ${strings.progress.sentenceOf(1, 3)}`)).toBeTruthy();
  expect(screen.getByText(strings.reading.instruction)).toBeTruthy();
  expect(screen.getByRole('button', { name: strings.speak.replay })).toBeTruthy();
  expect(speak).toHaveBeenCalledWith(strings.reading.instruction, expect.anything());
  expect(screen.queryByRole('button', { name: strings.reading.start })).toBeNull(); // no buttons

  await readSentence(1);
  expect(listen).toHaveBeenLastCalledWith(1, {
    segment_id: 'FAKE-s01',
    reference_text: words(1),
    wav_base64: 'UklGRg==',
  });

  // Sentence 2 carries the syllable cue chosen after sentence 1: "little" split in parts.
  await readSentence(2);
  // Sentence 3: spacing, chosen after sentence 2, is on.
  await readSentence(3);

  expect(await screen.findByText(strings.reading.finished)).toBeTruthy();
  await fireEvent.press(screen.getByText(strings.reading.home));
  expect(mockReplace).toHaveBeenCalledWith('/');
  expect(listen).toHaveBeenCalledTimes(3);
}, 20_000);

test('the support chosen after a sentence is drawn on the next one, not on it', async () => {
  PACING.afterReadingMs = 400; // long enough to see the kind words
  await render(<ReadingSession sessionId={1} />);
  expect(await screen.findByLabelText(words(1))).toBeTruthy();
  await act(async () => takes.at(-1)!.end());

  // Still sentence 1, with the kind words: nothing drawn on it, no word marked.
  expect(await screen.findByText(strings.feedback.neutral)).toBeTruthy();
  expect(screen.getByLabelText(words(1))).toBeTruthy();
  expect(screen.queryByText('·')).toBeNull();

  // Sentence 2: "little" carries the syllable dots.
  expect(await screen.findByLabelText(words(2))).toBeTruthy();
  expect(screen.getAllByText('·').length).toBeGreaterThan(0);
  expect(screen.getByText('litt')).toBeTruthy();
});

/** Every piece of text on screen, and every accessibility label. */
function shownText(): string[] {
  const out: string[] = [];
  const walk = (node: unknown): void => {
    if (typeof node === 'string') out.push(node);
    else if (Array.isArray(node)) node.forEach(walk);
    else if (node && typeof node === 'object') {
      const { props, children } = node as { props?: Record<string, unknown>; children?: unknown };
      if (typeof props?.accessibilityLabel === 'string') out.push(props.accessibilityLabel);
      walk(children);
    }
  };
  walk(screen.toJSON());
  return out;
}

test('nothing on screen says how a sentence was read', async () => {
  PACING.afterReadingMs = 400; // long enough to see the kind words
  await render(<ReadingSession sessionId={1} />);
  for (const n of [1, 2]) {
    await readSentence(n);
    expect(await screen.findByText(strings.feedback.neutral)).toBeTruthy();
    const shown = shownText();
    expect(shown.length).toBeGreaterThan(3);
    expect(shown.filter((text) => NOT_SAID.test(text))).toEqual([]);
  }
});

test('the microphone is off while the app speaks ("Hear it again"), then listens afresh', async () => {
  let finish: (() => void) | undefined;
  await render(<ReadingSession sessionId={1} />);
  expect(await screen.findByText(strings.listening)).toBeTruthy();
  const first = takes.at(-1)!;

  speak.mockImplementationOnce((_text, options) => {
    finish = options?.onDone;
  });
  await fireEvent.press(screen.getByRole('button', { name: strings.speak.replay }));
  expect(speak).toHaveBeenLastCalledWith(words(1), expect.anything());
  expect(first.cancelled).toBe(true);
  const during = takes.length;

  await act(async () => finish!());
  expect(takes.length).toBe(during + 1); // a fresh take once the app is quiet
});

test('a reading that could not be used asks gently, and listens again after', async () => {
  jest
    .spyOn(api, 'listenSegment')
    .mockRejectedValueOnce(new api.ApiError(422, 'analysis_failed', 'could not analyse'));
  await render(<ReadingSession sessionId={1} />);
  await readSentence(1);

  expect(await screen.findByText(strings.tryAgain.title)).toBeTruthy();
  expect(screen.getByText(strings.tryAgain.message)).toBeTruthy();
  const before = takes.length;
  await fireEvent.press(screen.getByText(strings.actions.ok));
  expect(takes.length).toBe(before + 1);
  expect(screen.getByLabelText(words(1))).toBeTruthy(); // the same sentence
});

/** Sentence 1's reading chooses these supports (for sentence 2). */
function sentenceOneChooses(...items: [intervention_id: string, word: string][]) {
  jest.spyOn(api, 'listenSegment').mockResolvedValueOnce({
    reading_session_id: 1,
    segment_id: 'FAKE-s01',
    position: 1,
    replayed: false,
    interventions: items.map(([intervention_id, word]) => ({
      error_type: 'phonological_substitution',
      intervention_id,
      word,
      label: 'A support',
      modality: 'audio',
      delivery: 'transient',
    })),
    analysis: { status: 'final', transcript: '', candidate_errors: [] },
  });
}

const spokenTexts = () => speak.mock.calls.map(([text]) => text);

test('a cue whose word is not in the next sentence is not shown, nor its word spoken', async () => {
  sentenceOneChooses(['pronunciation_playback', 'garden'], ['phoneme_audio_cue', 'window']);
  await render(<ReadingSession sessionId={1} />);
  await readSentence(1);

  // Straight to sentence 2, listening.
  expect(await screen.findByLabelText(words(2))).toBeTruthy();
  expect(await screen.findByText(strings.listening)).toBeTruthy();
  expect(screen.queryByText('garden')).toBeNull();
  expect(screen.queryByText('window')).toBeNull();
  expect(spokenTexts()).not.toContain('garden');
  expect(spokenTexts()).not.toContain('window');
});

test('a sound cue on a word plays only when its speaker is tapped', async () => {
  sentenceOneChooses(['pronunciation_playback', 'little']);
  await render(<ReadingSession sessionId={1} />);
  await readSentence(1);
  expect(await screen.findByLabelText(words(2))).toBeTruthy();
  expect(await screen.findByText(strings.listening)).toBeTruthy();

  // On screen, with its speaker, but silent until tapped.
  const button = screen.getByRole('button', { name: strings.reading.hearWord('little') });
  expect(spokenTexts()).not.toContain('little');

  const takesBefore = takes.length;
  await fireEvent.press(button);
  expect(speak).toHaveBeenLastCalledWith('little', expect.objectContaining({ rate: 0.9 }));
  // The microphone was off while it played, and listens afresh after.
  expect(takes.at(takesBefore - 1)!.cancelled).toBe(true);
  expect(takes.length).toBe(takesBefore + 1);
});

test('no microphone: a grown-up is asked, with a way to try again', async () => {
  record.mockRejectedValue(new MicUnavailable('NotAllowedError'));
  await render(<ReadingSession sessionId={1} />);

  expect(await screen.findByText(strings.reading.noMic)).toBeTruthy();
  record.mockImplementation(fakeTake); // the grown-up turned it on
  await fireEvent.press(screen.getByText(strings.actions.retry));
  expect(await screen.findByText(strings.listening)).toBeTruthy();
});

test('a slow story to fetch shows the app still working, until the story is there', async () => {
  let arrive: (passage: api.ReadingPassage) => void = () => {};
  jest
    .spyOn(api, 'getReadingPassage')
    .mockReturnValueOnce(new Promise((resolve) => (arrive = resolve)));

  await render(<ReadingSession sessionId={1} />);
  expect(screen.getByText(strings.reading.loading)).toBeTruthy();
  expect(screen.getByTestId('thinking-dots', { includeHiddenElements: true })).toBeTruthy();

  await act(async () => arrive(FAKE_PASSAGE));
  expect(await screen.findByText(strings.listening)).toBeTruthy();
  expect(screen.queryByText(strings.reading.loading)).toBeNull();
  expect(screen.queryByTestId('thinking-dots', { includeHiddenElements: true })).toBeNull();
});

test('each sentence shows the picture of its page, and only the sentence when there is none', async () => {
  const [first, ...rest] = FAKE_PASSAGE.sentences;
  jest.spyOn(api, 'getReadingPassage').mockResolvedValueOnce({
    ...FAKE_PASSAGE,
    sentences: [{ ...first, image_url: '/passage-images/FAKE/page_01.png' }, ...rest],
  });

  await render(<ReadingSession sessionId={1} />);
  const picture = await screen.findByLabelText(strings.reading.picture);
  expect(picture.props.source).toEqual({ uri: `${API_URL}/passage-images/FAKE/page_01.png` });

  await readSentence(1); // on to the second sentence, which has no picture
  expect(await screen.findByLabelText(words(2))).toBeTruthy();
  expect(screen.queryByTestId('story-picture')).toBeNull();
});

test('a picture that cannot be loaded leaves the sentence on its own', async () => {
  const [first, ...rest] = FAKE_PASSAGE.sentences;
  jest.spyOn(api, 'getReadingPassage').mockResolvedValueOnce({
    ...FAKE_PASSAGE,
    sentences: [{ ...first, image_url: '/passage-images/FAKE/missing.png' }, ...rest],
  });

  await render(<ReadingSession sessionId={1} />);
  const picture = await screen.findByLabelText(strings.reading.picture);
  await act(async () => picture.props.onError({ nativeEvent: { error: 'not found' } }));
  expect(screen.queryByTestId('story-picture')).toBeNull();
  expect(screen.getByText('red')).toBeTruthy();
});

test('the story is set in Lexend, the reading font', async () => {
  await render(<ReadingSession sessionId={1} />);
  const word = await screen.findByText('hen');
  expect(StyleSheet.flatten(word.props.style).fontFamily).toBe(fonts.story);
});

test('an unknown reading session has the way back home', async () => {
  jest
    .spyOn(api, 'getReadingPassage')
    .mockRejectedValueOnce(new api.ApiError(404, 'http_error', 'Reading session not found.'));

  await render(<ReadingSession sessionId={77} />);
  expect(await screen.findByText(strings.assessment.stuck)).toBeTruthy();
  expect(screen.queryByText(strings.actions.retry)).toBeNull();
  await fireEvent.press(screen.getByText(strings.assessment.back));
  expect(mockReplace).toHaveBeenCalledWith('/');
});

describe('Start reading (the result page)', () => {
  test('opens the reading session, and carries on with the open one next time', async () => {
    await render(<ResultRoute />);
    await fireEvent.press(screen.getByText(strings.reading.start));
    expect(mockPush).toHaveBeenLastCalledWith('/reading-session/1');

    await fireEvent.press(await screen.findByText(strings.reading.start));
    expect(mockPush).toHaveBeenCalledTimes(2);
    expect(mockPush).toHaveBeenLastCalledWith('/reading-session/1'); // 409: the open one
  });

  test('says so when the story cannot be opened', async () => {
    jest
      .spyOn(api, 'startReadingSession')
      .mockRejectedValueOnce(new api.ApiError(409, 'assessment_required', 'x'));
    await render(<ResultRoute />);
    await fireEvent.press(screen.getByText(strings.reading.start));

    expect(await screen.findByText(strings.reading.startProblem)).toBeTruthy();
    expect(mockPush).not.toHaveBeenCalled();
  });
});

describe('the story page fits the screen, its picture as big as there is room for', () => {
  const { reservedHeight, pictureMinHeight, screenPadding } = readingLayout;

  test.each([
    ['a laptop', 1280, 590],
    ['a large screen', 1920, 1080],
    ['a tablet', 768, 1024],
    ['a phone', 390, 844],
  ])('on %s (%i x %i)', (_name, width, height) => {
    const { pageWidth, pictureHeight } = storyPageSize(width, height);
    // The page is never wider than the screen, and leaves room for the bar and the sentence.
    expect(pageWidth).toBeLessThanOrEqual(width - 2 * screenPadding);
    expect(pictureHeight + reservedHeight).toBeLessThanOrEqual(Math.max(height, pictureMinHeight + reservedHeight));
    expect(pictureHeight).toBeGreaterThanOrEqual(pictureMinHeight);
  });

  test('on a short laptop screen the picture takes all the height left over', () => {
    expect(storyPageSize(1280, 590)).toEqual({ pageWidth: 640, pictureHeight: 590 - reservedHeight });
  });

  test('on a phone the picture is as wide as the page and not much taller than wide', () => {
    const { pageWidth, pictureHeight } = storyPageSize(390, 844);
    expect(pageWidth).toBe(390 - 2 * screenPadding);
    expect(pictureHeight).toBeLessThan(pageWidth);
  });
});
