// FE-11: the child's end screen shows no result; the grown-ups' screen shows the level, focus,
// skills, errors and reading set-up in plain words. Checked on the backend's six fixture profiles
// (the five levels, with both Stage 5 results).
import { render, screen } from '@testing-library/react-native';
// Pages opened by address use expo-router's own `screen`, which is a different one.
import { fireEvent, renderRouter, screen as page } from 'expo-router/testing-library';

import emerging from '../../backend/tests/fixtures/profiles/emerging_decoder.json';
import decoder from '../../backend/tests/fixtures/profiles/developing_decoder.json';
import reader from '../../backend/tests/fixtures/profiles/developing_reader.json';
import fluency from '../../backend/tests/fixtures/profiles/growing_fluency.json';
import good from '../../backend/tests/fixtures/profiles/independent_reader_good.json';
import needsSupport from '../../backend/tests/fixtures/profiles/independent_reader_needs_support.json';
import * as api from '../src/api/client';
import { ChildEndScreen } from '../src/assessment/screens/ChildEndScreen';
import { GrownUpResult } from '../src/grown-ups/GrownUpResult';
import { summarise } from '../src/grown-ups/summary';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
jest.mock('expo-font', () => ({ useFonts: () => [true, null] }));
jest.mock('@react-native-community/datetimepicker', () => jest.requireActual('react-native').View);
jest.mock('@react-native-picker/picker', () => {
  const { View } = jest.requireActual('react-native');
  return { Picker: Object.assign(View.bind(null), { Item: () => null }) };
});

const words = strings.grownUps;

// The fixtures hold what the API sends inside a result; the rest is filled in here.
function resultOf(fixture: unknown, changes: Partial<api.SessionResult> = {}): api.SessionResult {
  return {
    session_id: 1,
    child_id: 1,
    status: 'finished',
    ended_at: null,
    decision: null,
    ...(fixture as object),
    ...changes,
  } as api.SessionResult;
}

// What each fixture should say, written out by hand from the ticket's mapping.
const CASES = [
  {
    name: 'emerging_decoder',
    result: resultOf(emerging),
    level: 'Starting with letters and sounds',
    comprehension: null,
    focus: [
      'Hearing and playing with the sounds inside words.',
      'Learning the sound each letter makes.',
      'Reading short, simple words by sounding them out.',
    ],
    errors: ['swapping one sound for another'],
    setup: ['Text size: 32', 'Letter spacing: extra wide', 'Reading: one word at a time'],
    notChecked: 6,
    percents: { blending: 100, segmenting: 50, letter_sound: 33, simple_decoding: 33 },
  },
  {
    name: 'developing_decoder',
    result: resultOf(decoder),
    level: 'Putting sounds together into words',
    comprehension: null,
    focus: [
      'Reading letter pairs like "sh" and "ch", blends, and longer words.',
      'Sounding out new and made-up words.',
    ],
    errors: ['mixing up letters like b and d'],
    setup: ['Text size: 28', 'Letter spacing: wide', 'Reading: a few words at a time'],
    notChecked: 5,
    percents: { sight_word: 66 },
  },
  {
    name: 'developing_reader',
    result: resultOf(reader),
    level: 'Reading short sentences',
    comprehension: null,
    focus: ['Reading each word as it is written, without swapping or skipping words.'],
    errors: [
      'swapping one sound for another',
      'skipping words or letters',
      'stopping for a long time before words',
    ],
    setup: ['Text size: 24', 'Letter spacing: wide', 'Reading: one sentence at a time'],
    notChecked: 3,
    percents: { connected_text: 80 },
  },
  {
    name: 'growing_fluency',
    result: resultOf(fluency),
    level: 'Building reading speed',
    comprehension: null,
    focus: ['Reading a little faster.', 'Reading smoothly, with fewer stops.'],
    errors: ['stopping for a long time before words', 'saying words or parts of words again'],
    setup: ['Text size: 22', 'Letter spacing: wide', 'Reading: one sentence at a time'],
    notChecked: 2,
    percents: { fluency: 48, connected_text: 96 },
  },
  {
    name: 'independent_reader (understanding the story: good)',
    result: resultOf(good),
    level: 'Reading on their own',
    comprehension: 'Understanding the story: going well',
    focus: ['Thinking more deeply about what is read.'],
    errors: ['saying words or parts of words again'],
    setup: ['Text size: 18', 'Letter spacing: normal', 'Reading: a short paragraph at a time'],
    notChecked: 1,
    percents: { comprehension: 100 },
  },
  {
    name: 'independent_reader (understanding the story: needs support)',
    result: resultOf(needsSupport),
    level: 'Reading on their own',
    comprehension: 'Understanding the story: needs some support',
    focus: ['Understanding and remembering what is read.'],
    errors: ['saying words or parts of words again'],
    setup: ['Text size: 18', 'Letter spacing: normal', 'Reading: a short paragraph at a time'],
    notChecked: 1,
    percents: { comprehension: 50 },
  },
];

describe.each(CASES)('$name', (c) => {
  test('the summary uses the fixed wording', () => {
    const summary = summarise(c.result);

    expect(summary?.level).toBe(c.level);
    expect(summary?.comprehension).toBe(c.comprehension);
    expect(summary?.focus).toEqual(c.focus);
    expect(summary?.errors).toEqual(c.errors);
    expect(summary?.setup).toEqual(c.setup);
  });

  test('a skill that was not reached is "not checked", never 0', () => {
    const rows = summarise(c.result)?.skills ?? [];

    expect(rows).toHaveLength(Object.keys(words.skills).length);
    expect(rows.filter((row) => row.percent === null)).toHaveLength(c.notChecked);
    expect(rows.filter((row) => row.percent === 0)).toEqual([]);
    for (const [skill, percent] of Object.entries(c.percents)) {
      expect(rows.find((row) => row.skill === skill)?.percent).toBe(percent);
    }
  });

  test('the screen shows it', async () => {
    await render(<GrownUpResult result={c.result} />);

    expect(screen.getByText(c.level)).toBeTruthy();
    if (c.comprehension) expect(screen.getByText(c.comprehension)).toBeTruthy();
    for (const line of c.focus) expect(screen.getByText(line)).toBeTruthy();
    for (const line of c.errors) expect(screen.getByText(`• ${line}`)).toBeTruthy();
    for (const line of c.setup) expect(screen.getByText(line)).toBeTruthy();
    expect(screen.getAllByText(words.notChecked)).toHaveLength(c.notChecked);
    expect(screen.queryByText(words.percent(0))).toBeNull();
  });
});

test('every skill, level, focus and error has words', () => {
  const fixtures = [emerging, decoder, reader, fluency, good, needsSupport];
  for (const { learner_profile: p, skill_profile } of fixtures) {
    expect(words.levels).toHaveProperty(p.reading_profile);
    for (const focus of p.instructional_focus) expect(words.focus).toHaveProperty(focus);
    for (const error of p.top_error_types) expect(words.errors).toHaveProperty(error);
    for (const skill of Object.keys(skill_profile.skills)) expect(words.skills).toHaveProperty(skill);
  }
});

test('a bar is drawn only for a skill that was checked', async () => {
  await render(<GrownUpResult result={resultOf(emerging)} />);

  expect(screen.getByLabelText(words.skillAt(words.skills.letter_sound, 33))).toBeTruthy();
  expect(screen.getByLabelText(words.skillNotChecked(words.skills.fluency))).toBeTruthy();
  expect(screen.getAllByRole('progressbar')).toHaveLength(4);
});

test('no pattern in the errors, and only a little reading behind them, says so', async () => {
  const base = resultOf(good);
  const profile = { ...base.learner_profile!, top_error_types: [], error_evidence_level: 'low' as const };
  await render(<GrownUpResult result={{ ...base, learner_profile: profile }} />);

  expect(screen.getByText(words.noErrors)).toBeTruthy();
  expect(screen.getByText(words.fewWords)).toBeTruthy();
});

test('a session that placed nobody shows a gentle message and no figures', async () => {
  const stopped = resultOf(emerging, { learner_profile_updated: false });
  expect(summarise(stopped)).toBeNull();
  await render(<GrownUpResult result={stopped} />);

  expect(screen.getByText(words.notEnough)).toBeTruthy();
  expect(screen.queryByText(words.levelHeading)).toBeNull();
  expect(screen.queryByText(words.notChecked)).toBeNull();
});

test('no level in the profile also shows the gentle message', () => {
  const base = resultOf(emerging);
  const noLevel = { ...base, learner_profile: { ...base.learner_profile!, reading_profile: null } };

  expect(summarise(noLevel)).toBeNull();
  expect(summarise({ ...base, learner_profile: null })).toBeNull();
});

test('a value the app has no words for yet is left out, not shown blank', () => {
  const base = resultOf(emerging);
  const profile = { ...base.learner_profile!, top_error_types: ['something_new'] };

  const summary = summarise({ ...base, learner_profile: profile as never });
  expect(summary?.errors).toEqual([]);
});

describe('the child end screen', () => {
  test('is a celebration with no level, skill or error on it', async () => {
    await render(<ChildEndScreen childId={2} sessionId={5} />);

    expect(screen.getByText(strings.assessment.done)).toBeTruthy();
    expect(screen.getByRole('button', { name: strings.reading.start })).toBeTruthy();
    for (const level of Object.values(words.levels)) expect(screen.queryByText(level)).toBeNull();
    expect(screen.queryByText(words.skillsHeading)).toBeNull();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  test('the results button opens that session', async () => {
    const app = await renderRouter({
      index: () => <ChildEndScreen childId={2} sessionId={5} />,
      'grown-ups/[childId]': () => null,
    });
    const gate = page.getByRole('button', { name: words.open });

    expect(app.getPathname()).toBe('/');
    await fireEvent.press(gate);

    expect(app).toHavePathname('/grown-ups/2');
    expect(app).toHaveSearchParams({ childId: '2', sessionId: '5' });
  });
});

describe('the grown-ups route, on the fake API', () => {
  test('shows the result of the child\'s current profile when no session is given', async () => {
    await renderRouter('app', { initialUrl: '/grown-ups/2' });

    expect(await page.findByText(words.levels.developing_reader)).toBeTruthy();
    expect(page.getByText(words.focus.accuracy_fewer_substitutions_omissions)).toBeTruthy();
    // The fake has no skill figures, so every skill is "not checked".
    expect(page.getAllByText(words.notChecked)).toHaveLength(Object.keys(words.skills).length);
  });

  test('a problem can be tried again', async () => {
    const fetched = jest
      .spyOn(api, 'getResult')
      .mockRejectedValueOnce(new api.ApiError(0, 'network_error', 'Cannot reach the server.'));
    await renderRouter('app', { initialUrl: '/grown-ups/2?sessionId=1' });

    expect(await page.findByText(words.problem)).toBeTruthy();
    await fireEvent.press(page.getByRole('button', { name: strings.actions.retry }));

    expect(await page.findByText(words.levels.developing_reader)).toBeTruthy();
    expect(fetched).toHaveBeenCalledTimes(2);
    fetched.mockRestore();
  });
});
