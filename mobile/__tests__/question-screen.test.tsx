// The comprehension question screen (Stage 5): options, one tap answers, no way back to the story.
import { fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { FAKE_STEPS } from '../src/api/fake';
import type { ItemStep } from '../src/assessment/runner';
import { QuestionScreen } from '../src/assessment/screens/QuestionScreen';
import { strings } from '../src/strings';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));

const [FIRST] = FAKE_STEPS.filter((s) => s.item.target === 'question') as ItemStep[];
const { question } = FIRST.item.prompt as { question: string };

const actions = { micCheck: jest.fn(), listen: jest.fn(), tap: jest.fn(), carryOn: jest.fn() };

function show(busy = false) {
  return render(
    <QuestionScreen step={FIRST} busy={busy} notHeard={0} stored={false} actions={actions} />,
  );
}

beforeEach(() => jest.clearAllMocks());

test('shows the question, its options as big tiles, and the progress', async () => {
  await show();

  expect(screen.getByText(question)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'On a log' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'On a bed' })).toBeTruthy();
  expect(screen.getByLabelText('Part 5. Question 1 of 4')).toBeTruthy();
});

test('reads the question aloud, and a button reads it again', async () => {
  await show();
  expect(Speech.speak).toHaveBeenCalledWith(question, expect.anything());

  await fireEvent.press(screen.getByRole('button', { name: strings.speak.replay }));
  expect(jest.mocked(Speech.speak).mock.calls.length).toBeGreaterThan(1);
});

test('one tap sends the id of the tapped option', async () => {
  await show();

  await fireEvent.press(screen.getByRole('button', { name: 'On a bed' }));

  expect(actions.tap).toHaveBeenCalledTimes(1);
  expect(actions.tap).toHaveBeenCalledWith('b');
});

test('while an answer is on its way the tiles do not take another tap', async () => {
  await show(true);

  await fireEvent.press(screen.getByRole('button', { name: 'On a log' }));

  expect(actions.tap).not.toHaveBeenCalled();
});

test('the story is not shown again, there is no skip, and nothing says if an answer was right', async () => {
  await show();

  // The only buttons are the replay and the answers.
  expect(screen.getAllByRole('button')).toHaveLength(3);
  expect(screen.queryByText(/story/i)).toBeNull();
  expect(screen.queryByText(/skip/i)).toBeNull();
  expect(screen.queryByText(/correct|wrong|right/i)).toBeNull();
});
