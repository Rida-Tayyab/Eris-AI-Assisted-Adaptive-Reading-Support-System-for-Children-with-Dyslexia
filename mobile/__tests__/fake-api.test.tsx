// With the fake API on, the app goes through every step type with no backend.
import { fireEvent, render, screen } from '@testing-library/react-native';

import HomeScreen from '../app/index';
import { FAKE_STEPS } from '../src/api/fake';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));

const realFetch = globalThis.fetch;

afterAll(() => {
  globalThis.fetch = realFetch;
});

test('runs through one item of every type without a backend', async () => {
  globalThis.fetch = jest.fn(() => Promise.reject(new Error('no backend')));

  await render(<HomeScreen />);
  expect(await screen.findByText(strings.home.connected)).toBeTruthy();

  await fireEvent.press(screen.getByText(strings.fake.start));
  for (const { kind, item } of FAKE_STEPS) {
    const { instruction, question, text } = item.prompt as Record<string, string | undefined>;
    expect(await screen.findByText(`${kind} · ${item.response_type}`)).toBeTruthy();
    expect(await screen.findByText(String(instruction ?? text ?? question))).toBeTruthy();
    await fireEvent.press(screen.getByText(strings.fake.next));
  }
  expect(await screen.findByText('finished')).toBeTruthy();

  const seen = new Set(FAKE_STEPS.flatMap((s) => [s.kind, s.item.response_type]));
  expect([...seen].sort()).toEqual([
    'choice',
    'item',
    'mic_check',
    'passage',
    'practice',
    'speech',
    'stage_transition',
    'tap',
  ]);
  expect(globalThis.fetch).not.toHaveBeenCalled();
});
