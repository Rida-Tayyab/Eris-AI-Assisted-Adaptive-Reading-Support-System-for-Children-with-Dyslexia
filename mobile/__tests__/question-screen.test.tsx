// The comprehension question screen (Stage 5): options, one tap answers, the story on request.
import { fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';

import { FAKE_STEPS } from '../src/api/fake';
import type { ItemStep } from '../src/assessment/runner';
import { QuestionScreen } from '../src/assessment/screens/QuestionScreen';
import { strings } from '../src/strings';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));

const [FIRST, SECOND] = FAKE_STEPS.filter((s) => s.item.target === 'question') as ItemStep[];
const prompt = FIRST.item.prompt as { question: string; passage: { title: string; text: string } };
const { lookAtStory, backToQuestion } = strings.assessment;

const actions = { micCheck: jest.fn(), listen: jest.fn(), tap: jest.fn(), carryOn: jest.fn() };

function show(step: ItemStep = FIRST, busy = false) {
  return render(
    <QuestionScreen step={step} busy={busy} notHeard={0} stored={false} actions={actions} />,
  );
}

beforeEach(() => jest.clearAllMocks());

test('shows the question, its options as big tiles, and the progress', async () => {
  await show();

  expect(screen.getByText(prompt.question)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'On a log' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'On a bed' })).toBeTruthy();
  expect(screen.getByLabelText('Part 5. Question 1 of 4')).toBeTruthy();
});

test('reads the question aloud, and a button reads it again', async () => {
  await show();
  expect(Speech.speak).toHaveBeenCalledWith(prompt.question, expect.anything());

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
  await show(FIRST, true);

  await fireEvent.press(screen.getByRole('button', { name: 'On a log' }));

  expect(actions.tap).not.toHaveBeenCalled();
});

test('"Look at the story" shows the story again and "Back to the question" returns', async () => {
  await show();
  expect(screen.queryByText(prompt.passage.text)).toBeNull();

  await fireEvent.press(screen.getByRole('button', { name: lookAtStory }));
  expect(screen.getByText(prompt.passage.title)).toBeTruthy();
  expect(screen.getByText(prompt.passage.text)).toBeTruthy();
  // The question stays in view, the answers wait.
  expect(screen.getByText(prompt.question)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'On a log' })).toBeNull();
  // Looking is not an answer.
  expect(actions.tap).not.toHaveBeenCalled();

  await fireEvent.press(screen.getByRole('button', { name: backToQuestion }));
  expect(screen.queryByText(prompt.passage.text)).toBeNull();
  expect(screen.getByRole('button', { name: 'On a log' })).toBeTruthy();
});

test('showing the story does not read the question out again', async () => {
  await show();
  const spoken = jest.mocked(Speech.speak).mock.calls.length;

  await fireEvent.press(screen.getByRole('button', { name: lookAtStory }));
  await fireEvent.press(screen.getByRole('button', { name: backToQuestion }));

  expect(jest.mocked(Speech.speak).mock.calls.length).toBe(spoken);
});

test('without a story there is no "Look at the story" button', async () => {
  const { passage, ...bare } = prompt;
  await show({ ...SECOND, item: { ...SECOND.item, prompt: bare } });

  expect(passage).toBeTruthy();
  expect(screen.queryByRole('button', { name: lookAtStory })).toBeNull();
  expect(screen.getByRole('button', { name: 'A bug' })).toBeTruthy();
});

test('there is no skip, and nothing says whether an answer was right', async () => {
  await show();

  expect(screen.queryByText(/skip/i)).toBeNull();
  expect(screen.queryByText(/correct|wrong|right/i)).toBeNull();
});
