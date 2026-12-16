// The grown-ups' summary (reached from the child's end screen by a button), on the real
// routes and the fake API.
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import * as api from '../src/api/client';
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

const { summary } = strings;

afterEach(() => jest.restoreAllMocks());

test("the child's end screen shows nothing about the answers, and tapping opens the summary", async () => {
  const app = await renderRouter('app', { initialUrl: '/result/2' });
  expect(await screen.findByText(strings.result.message)).toBeTruthy();
  expect(screen.queryByText(summary.level.title)).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: summary.open }));

  expect(await screen.findByText(summary.level.title)).toBeTruthy();
  expect(app.getPathname()).toBe('/summary/2');
});

test('the summary names the reading level, the focus and the patterns from the profile', async () => {
  await renderRouter('app', { initialUrl: '/summary/2' });

  // The fake profile: developing_reader, one focus area, no patterns, little evidence.
  expect(await screen.findByText(summary.level.names.developing_reader)).toBeTruthy();
  expect(screen.getByText(summary.level.of(3, 5))).toBeTruthy();
  expect(
    screen.getByText(`• ${summary.focus.areas.accuracy_fewer_substitutions_omissions}`),
  ).toBeTruthy();
  expect(screen.getByText(summary.patterns.none)).toBeTruthy();
  expect(screen.getByText(summary.patterns.evidence.low)).toBeTruthy();
  // The fake result has no skill details.
  expect(screen.getByText(summary.skills.none)).toBeTruthy();
});

test('skills and error patterns appear when the server sends them', async () => {
  const learner = await api.getLearnerProfile(2);
  jest.spyOn(api, 'getLearnerProfile').mockResolvedValue({
    ...learner,
    top_error_types: ['visual_reversal'],
  });
  const result = await api.getResult(1);
  jest.spyOn(api, 'getResult').mockResolvedValue({
    ...result,
    skill_profile: {
      skills: {
        blending: { score: 0.8, n_scorable: 5, n_unscorable: 0, confidence: 'high', mean_response_time_ms: null, n_unreliable: 0 },
        segmenting: null,
      },
    } as never,
  });

  await renderRouter('app', { initialUrl: '/summary/2' });

  expect(await screen.findByText(`• ${summary.patterns.types.visual_reversal}`)).toBeTruthy();
  expect(await screen.findByLabelText(`${summary.skills.names.blending}: 80%`)).toBeTruthy();
  expect(screen.queryByText(summary.skills.names.segmenting)).toBeNull();
});

test('a failed load says so and can be tried again', async () => {
  const load = jest
    .spyOn(api, 'getLearnerProfile')
    .mockRejectedValueOnce(new api.ApiError(0, 'network_error', 'down'));

  await renderRouter('app', { initialUrl: '/summary/2' });
  expect(await screen.findByText(summary.problem)).toBeTruthy();

  await act(async () => {
    fireEvent.press(screen.getByRole('button', { name: strings.actions.retry }));
  });

  expect(await screen.findByText(summary.level.title)).toBeTruthy();
  expect(load).toHaveBeenCalledTimes(2);
});
