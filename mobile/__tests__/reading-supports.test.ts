// Where a support is shown (supports.ts) and how a sentence is drawn (display.ts). Pure.
import type { PassageSentence, PassageToken, TriggeredIntervention } from '../src/api/client';
import {
  chunkTokens,
  confusableIndexes,
  hasConfusableLetter,
  isMultiSyllable,
  splitForDisplay,
  wordGroups,
} from '../src/reading-session/display';
import {
  afterReading,
  deliver,
  emptyFlow,
  type Flow,
  hasSound,
  sameWord,
  type Support,
} from '../src/reading-session/supports';

/** A sentence from words, each with the phones given (or one phone per letter). */
function sentenceOf(text: string, phones: Record<string, string[]> = {}): PassageSentence {
  let n = 0;
  const tokens: PassageToken[] = text
    .split(/(\s+|[.,])/)
    .filter(Boolean)
    .map((part) =>
      /^[A-Za-z']+$/.test(part)
        ? { text: part, word_index: n++, phones: phones[part] ?? [...part.toLowerCase()] }
        : { text: part, word_index: null, phones: null },
    );
  return { number: 1, segment_id: 'P-s01', text, tokens, image_url: null };
}

const item = (
  intervention_id: string,
  word: string | null,
  { delivery = 'transient', sound = null as string | null } = {},
): Support => ({
  error_type: 'phonological_substitution',
  intervention_id,
  word,
  label: intervention_id,
  modality: 'visual_cue',
  delivery,
  sound,
});

const queued = (...queue: Support[]): Flow => ({ queue, persistent: [] });

const cuedWords = (sentence: PassageSentence, onWord: Record<number, Support>) =>
  sentence.tokens.filter((t) => t.word_index !== null && t.word_index in onWord).map((t) => t.text);

describe('deliver: what the next sentence is shown with', () => {
  test('a word cue goes on its word, wherever and however often it appears', () => {
    const sentence = sentenceOf('Ran and RAN, the cat ran.');
    const { onWord, standalone, flow } = deliver(queued(item('pronunciation_playback', 'ran')), sentence);

    expect(cuedWords(sentence, onWord)).toEqual(['Ran', 'RAN', 'ran']);
    expect(standalone).toEqual([]);
    expect(flow.queue).toEqual([]); // used up
  });

  test('syllable cues spread to every multi-syllable word', () => {
    const sentence = sentenceOf('The rabbit sat in the garden.');
    const { onWord } = deliver(queued(item('syllable_highlight', 'rabbit')), sentence);

    expect(cuedWords(sentence, onWord)).toEqual(['rabbit', 'garden']);
  });

  test('letter anchoring spreads to every word with a mirror-image letter', () => {
    const sentence = sentenceOf('A big dog sat up.');
    const { onWord } = deliver(queued(item('letter_anchoring', 'bed')), sentence);

    expect(cuedWords(sentence, onWord)).toEqual(['big', 'dog', 'up']);
  });

  test('with no such word, the cue goes on the words with the same sound', () => {
    const sentence = sentenceOf('Ten men ran.', { Ten: ['t', 'ɛ', 'n'], men: ['m', 'ɛ', 'n'] });
    const { onWord, standalone } = deliver(
      queued(item('syllable_highlight', 'pen', { sound: 'ɛ' })),
      sentence,
    );

    expect(cuedWords(sentence, onWord)).toEqual(['Ten', 'men']);
    expect(standalone).toEqual([]);
  });

  test('the same-sound fallback is only for spreading cues, and only with a sound', () => {
    const sentence = sentenceOf('Ten men ran.', { Ten: ['t', 'ɛ', 'n'] });

    const audio = deliver(queued(item('pronunciation_playback', 'pen', { sound: 'ɛ' })), sentence);
    expect(audio.standalone).toHaveLength(1);
    const noSound = deliver(queued(item('syllable_highlight', 'pen')), sentence);
    expect(noSound.standalone).toHaveLength(1);
  });

  test('a word without phones never matches a sound', () => {
    const token = { text: 'men', word_index: 0, phones: null };

    expect(hasSound(token, 'ɛ')).toBe(false);
    expect(hasSound({ ...token, phones: ['m', 'ɛ', 'n'] }, 'ɛ')).toBe(true);
  });

  test('a cue that finds no word is shown on its own', () => {
    const sentence = sentenceOf('A cat sat.');
    const { onWord, standalone } = deliver(queued(item('pronunciation_playback', 'dog')), sentence);

    expect(onWord).toEqual({});
    expect(standalone).toMatchObject([{ word: 'dog' }]);
  });

  test('a cue on its own word wins over one spread onto it; of two spread, the first wins', () => {
    const sentence = sentenceOf('The rabbit is bigger.');
    const { onWord } = deliver(
      queued(
        item('syllable_highlight', 'garden'),
        item('morpheme_highlight', 'pond'),
        item('pronunciation_playback', 'bigger'),
      ),
      sentence,
    );

    expect(onWord[1].intervention_id).toBe('syllable_highlight'); // rabbit: spread, first queued
    expect(onWord[3].intervention_id).toBe('pronunciation_playback'); // bigger: its own word
  });

  test('a persistent support switches on once and stays on', () => {
    const spacing = item('spacing', null, { delivery: 'persistent' });
    const first = deliver(queued(spacing), sentenceOf('A cat.'));
    const again = deliver({ ...first.flow, queue: [spacing] }, sentenceOf('A dog.'));
    const later = deliver(again.flow, sentenceOf('A hen.'));

    expect(first.flow.persistent).toHaveLength(1);
    expect(again.flow.persistent).toHaveLength(1);
    expect(later.flow.persistent).toMatchObject([{ intervention_id: 'spacing' }]);
  });
});

describe('afterReading: what a reading queues for the next sentence', () => {
  const chosen = (intervention_id: string, word: string): TriggeredIntervention => ({
    error_type: 'phonological_substitution',
    intervention_id,
    word,
    label: intervention_id,
    modality: 'visual_cue',
    delivery: 'transient',
  });

  test('queues the supports with the sound each was chosen for', () => {
    const flow = afterReading(
      emptyFlow(),
      [
        { type: 'phonological_substitution', word: 'pen', expected: 'ɛ' },
        { type: 'visual_reversal', word: 'bed', expected: 'b' },
      ],
      [chosen('syllable_highlight', 'pen')],
    );

    expect(flow.queue).toMatchObject([{ intervention_id: 'syllable_highlight', sound: 'ɛ' }]);
  });

  test('replaces the queue, so a replayed reading does not add twice; keeps what is on', () => {
    const on = item('spacing', null, { delivery: 'persistent' });
    const once = afterReading({ queue: [], persistent: [on] }, [], [chosen('a', 'x')]);
    const twice = afterReading(once, [], [chosen('a', 'x')]);

    expect(twice.queue).toHaveLength(1);
    expect(twice.persistent).toEqual([on]);
  });

  test('a support with no matching slip has no sound; a repetition is matched by what was heard', () => {
    const flow = afterReading(
      emptyFlow(),
      [{ type: 'repetition', heard: 'the' }],
      [chosen('pronunciation_playback', 'cat'), { ...chosen('x', 'the'), error_type: 'repetition' }],
    );

    expect(flow.queue.map((s) => s.sound)).toEqual([null, null]);
  });
});

test('words match whatever their case or punctuation', () => {
  expect(sameWord('RAN,', 'ran')).toBe(true);
  expect(sameWord('“Yes', 'yes')).toBe(true);
  expect(sameWord('', '')).toBe(false);
  expect(sameWord(null, 'a')).toBe(false);
});

describe('display', () => {
  test.each([
    ['mat', ['m', 'at']],
    ['rabbit', ['rab', 'bit']],
    ['garden', ['gar', 'den']],
    ['banana', ['ba', 'na', 'na']],
    ['egg', ['egg']],
    ['hmm', ['hmm']],
  ])('splitForDisplay(%s)', (word, parts) => {
    expect(splitForDisplay(word)).toEqual(parts);
    expect(parts.join('')).toBe(word);
  });

  test.each([
    ['rabbit', true],
    ['little', true],
    ['wanted', true],
    ['time', false],
    ['played', false],
    ['cat', false],
  ])('isMultiSyllable(%s) is %s', (word, multi) => {
    expect(isMultiSyllable(word)).toBe(multi);
  });

  test('mirror-image letters are b, d, p and q', () => {
    expect(confusableIndexes('Bedpq')).toEqual([0, 2, 3, 4]);
    expect(hasConfusableLetter('cat')).toBe(false);
    expect(hasConfusableLetter(null)).toBe(false);
  });

  test('shorter chunks hold at most three words each and lose nothing', () => {
    const { tokens } = sentenceOf('The red hen sat on a log.');
    const chunks = chunkTokens(tokens);

    expect(chunks.map((c) => c.filter((t) => t.word_index !== null).length)).toEqual([3, 3, 1]);
    expect(chunks.flat()).toEqual(tokens);
  });

  test('word groups keep punctuation with its word and split at white space', () => {
    const groups = wordGroups([
      { text: '“', word_index: null, phones: null },
      { text: 'Yes', word_index: 0, phones: null },
      { text: ',” ', word_index: null, phones: null },
      { text: 'said', word_index: 1, phones: null },
      { text: ' ', word_index: null, phones: null },
      { text: 'hen', word_index: 2, phones: null },
      { text: '.', word_index: null, phones: null },
    ]);

    expect(groups.map((g) => g.map((p) => p.text).join(''))).toEqual(['“Yes,”', 'said', 'hen.']);
    expect(groups.flat().filter((p) => p.token).map((p) => p.text)).toEqual(['Yes', 'said', 'hen']);
  });
});
