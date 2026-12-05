import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react-native';
import * as Speech from 'expo-speech';
import { StyleSheet } from 'react-native';

import {
  BigButton,
  ChoiceTile,
  FriendlyPopup,
  ListeningIndicator,
  ProgressDots,
  SpeakButton,
  ThinkingIndicator,
} from '../src/components';
import { readAloud } from '../src/speech';
import { strings } from '../src/strings';
import { minimumSize, standardPalette } from '../src/theme/tokens';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
const speak = jest.mocked(Speech.speak);
const stop = jest.mocked(Speech.stop);

beforeEach(() => {
  speak.mockReset();
  stop.mockReset();
});

type Callbacks = { onDone: () => void; onStopped: () => void };
const callbacksOf = (call: number) => speak.mock.calls[call][1] as unknown as Callbacks;

const styleOf = (element: { props: { style?: unknown } }) => {
  const style = element.props.style;
  return StyleSheet.flatten(typeof style === 'function' ? style({ pressed: false }) : style);
};

describe('BigButton', () => {
  test('shows its label and calls onPress', async () => {
    const onPress = jest.fn();
    await render(<BigButton label={strings.actions.next} onPress={onPress} />);
    await fireEvent.press(screen.getByRole('button', { name: strings.actions.next }));
    expect(onPress).toHaveBeenCalledTimes(1);
  });

  test('is a big target', async () => {
    await render(<BigButton label="Next" onPress={jest.fn()} />);
    const style = styleOf(screen.getByRole('button'));
    expect(style.minHeight).toBeGreaterThanOrEqual(minimumSize.touchTarget);
    expect(style.minWidth).toBeGreaterThanOrEqual(minimumSize.touchTarget);
  });

  test('primary and secondary look different', async () => {
    await render(
      <>
        <BigButton label="One" onPress={jest.fn()} />
        <BigButton label="Two" variant="secondary" onPress={jest.fn()} />
      </>,
    );
    expect(styleOf(screen.getByRole('button', { name: 'One' })).backgroundColor).toBe(
      standardPalette.accent,
    );
    expect(styleOf(screen.getByRole('button', { name: 'Two' })).backgroundColor).toBe(
      standardPalette.surface,
    );
  });

  test('does nothing when disabled', async () => {
    const onPress = jest.fn();
    await render(<BigButton label="Next" disabled onPress={onPress} />);
    await fireEvent.press(screen.getByRole('button'));
    expect(onPress).not.toHaveBeenCalled();
    expect(screen.getByRole('button')).toBeDisabled();
  });
});

describe('ChoiceTile', () => {
  test('calls onPress and reports selected state', async () => {
    const onPress = jest.fn();
    const view = await render(<ChoiceTile label="d" kind="letter" onPress={onPress} />);
    await fireEvent.press(screen.getByRole('button', { name: 'd' }));
    expect(onPress).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button')).not.toBeSelected();

    await view.rerender(<ChoiceTile label="d" kind="letter" selected onPress={onPress} />);
    expect(screen.getByRole('button')).toBeSelected();
    expect(screen.getByTestId('tick')).toBeTruthy();
  });

  test('is at least 64 and letters use the big type', async () => {
    await render(
      <>
        <ChoiceTile label="b" kind="letter" onPress={jest.fn()} />
        <ChoiceTile label="ship" onPress={jest.fn()} />
      </>,
    );
    for (const name of ['b', 'ship']) {
      const style = styleOf(screen.getByRole('button', { name }));
      expect(style.minHeight).toBeGreaterThanOrEqual(minimumSize.touchTarget);
      expect(style.minWidth).toBeGreaterThanOrEqual(minimumSize.touchTarget);
    }
    expect(styleOf(screen.getByText('b')).fontSize).toBeGreaterThanOrEqual(minimumSize.letter);
    expect(styleOf(screen.getByText('ship')).fontSize).toBeGreaterThanOrEqual(minimumSize.word);
  });

  test('selected is shown by the gradient and a tick, not colour alone', async () => {
    const view = await render(<ChoiceTile label="d" kind="letter" onPress={jest.fn()} />);
    expect(screen.queryByTestId('accent-fill')).toBeNull();
    expect(screen.queryByTestId('tick')).toBeNull();

    await view.rerender(<ChoiceTile label="d" kind="letter" selected onPress={jest.fn()} />);
    expect(screen.getByTestId('accent-fill')).toBeTruthy();
    expect(screen.getByTestId('tick')).toBeTruthy();
  });

  test('does nothing when disabled', async () => {
    const onPress = jest.fn();
    await render(<ChoiceTile label="cat" disabled onPress={onPress} />);
    await fireEvent.press(screen.getByRole('button'));
    expect(onPress).not.toHaveBeenCalled();
  });
});

describe('ProgressDots', () => {
  test('marks done, current and coming items from the progress object', async () => {
    await render(<ProgressDots progress={{ stage: 2, item_number: 3, items_in_stage: 5 }} />);
    expect(screen.getAllByTestId('dot-done')).toHaveLength(2);
    expect(screen.getAllByTestId('dot-current')).toHaveLength(1);
    expect(screen.getAllByTestId('dot-todo')).toHaveLength(2);
    expect(screen.getByText(strings.progress.part(2))).toBeTruthy();
    expect(screen.getByLabelText(/Part 2\. Question 3 of 5/)).toBeTruthy();
  });

  test('a story is "Story" and its sentences, not parts and questions', async () => {
    await render(
      <ProgressDots kind="story" progress={{ stage: 1, item_number: 2, items_in_stage: 9 }} />,
    );
    expect(screen.getByText(strings.progress.story)).toBeTruthy();
    expect(screen.queryByText(strings.progress.part(1))).toBeNull();
    expect(screen.getByLabelText('Story. Sentence 2 of 9')).toBeTruthy();
    expect(screen.getAllByTestId('dot-todo')).toHaveLength(7);
  });

  test('during practice only the part is announced, with no question number or value', async () => {
    await render(<ProgressDots progress={{ stage: 1, item_number: 0, items_in_stage: 4 }} />);
    const bar = screen.getByLabelText(strings.progress.part(1));
    expect(bar.props.accessibilityLabel).toBe(strings.progress.part(1));
    expect(bar.props.accessibilityValue?.now).toBeUndefined();
  });

  test('before the first item (practice) no dot is current', async () => {
    await render(<ProgressDots progress={{ stage: 1, item_number: 0, items_in_stage: 4 }} />);
    expect(screen.queryByTestId('dot-current')).toBeNull();
    expect(screen.getAllByTestId('dot-todo')).toHaveLength(4);
  });

  test('the current dot is bigger than the others', async () => {
    await render(<ProgressDots progress={{ stage: 2, item_number: 1, items_in_stage: 3 }} />);
    const current = styleOf(screen.getByTestId('dot-current'));
    const other = styleOf(screen.getAllByTestId('dot-todo')[0]);
    expect(current.width).toBeGreaterThan(other.width as number);
  });
});

describe('ListeningIndicator and ThinkingIndicator', () => {
  test('listening says "I\'m listening" and hides when not active', async () => {
    const view = await render(<ListeningIndicator />);
    expect(screen.getByText(strings.listening)).toBeTruthy();
    await view.rerender(<ListeningIndicator active={false} />);
    expect(screen.queryByText(strings.listening)).toBeNull();
  });

  test('thinking says "Let me think" and hides when not visible', async () => {
    const view = await render(<ThinkingIndicator />);
    expect(screen.getByText(strings.thinking)).toBeTruthy();
    await view.rerender(<ThinkingIndicator visible={false} />);
    expect(screen.queryByText(strings.thinking)).toBeNull();
  });
});

describe('FriendlyPopup', () => {
  const props = {
    title: strings.moveCloser.title,
    message: strings.moveCloser.message,
  };

  test('shows the message, reads it aloud and closes with OK', async () => {
    const onClose = jest.fn();
    await render(<FriendlyPopup visible {...props} onClose={onClose} />);
    expect(screen.getByText(props.title)).toBeTruthy();
    expect(screen.getByText(props.message)).toBeTruthy();
    expect(screen.getByTestId('pip', { includeHiddenElements: true })).toBeTruthy();
    expect(speak).toHaveBeenCalledWith(`${props.title}. ${props.message}`, expect.anything());

    await fireEvent.press(screen.getByRole('button', { name: strings.actions.ok }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test('cuts off other speech before reading, instead of queuing behind it', async () => {
    await render(<FriendlyPopup visible {...props} onClose={jest.fn()} />);
    expect(stop.mock.invocationCallOrder[0]).toBeLessThan(speak.mock.invocationCallOrder[0]);
  });

  test('stops its own message when it closes', async () => {
    const view = await render(<FriendlyPopup visible {...props} onClose={jest.fn()} />);
    stop.mockClear();
    await view.rerender(<FriendlyPopup visible={false} {...props} onClose={jest.fn()} />);
    expect(stop).toHaveBeenCalledTimes(1);
  });

  test('closing does not cut off a reading started after its message', async () => {
    const view = await render(<FriendlyPopup visible {...props} onClose={jest.fn()} />);
    readAloud('Read the word out loud.');
    stop.mockClear();
    await view.rerender(<FriendlyPopup visible={false} {...props} onClose={jest.fn()} />);
    expect(stop).not.toHaveBeenCalled();
  });

  test('shows and speaks nothing while hidden', async () => {
    await render(<FriendlyPopup visible={false} {...props} onClose={jest.fn()} />);
    expect(screen.queryByText(props.title)).toBeNull();
    expect(speak).not.toHaveBeenCalled();
  });
});

describe('SpeakButton', () => {
  test('speaks the instruction, and speaks it again on replay', async () => {
    await render(<SpeakButton text="Read the word out loud." />);
    const button = screen.getByRole('button', { name: strings.speak.replay });

    await fireEvent.press(button);
    expect(speak).toHaveBeenCalledTimes(1);
    expect(speak).toHaveBeenLastCalledWith('Read the word out loud.', expect.anything());

    await fireEvent.press(button);
    expect(speak).toHaveBeenCalledTimes(2);
    expect(speak).toHaveBeenLastCalledWith('Read the word out loud.', expect.anything());
    // Each press cuts off the previous reading first.
    expect(stop).toHaveBeenCalledTimes(2);
  });

  test('shows it is playing until the speech finishes', async () => {
    await render(<SpeakButton text="Hello" />);
    await fireEvent.press(screen.getByRole('button'));
    expect(screen.getByRole('button')).toBeBusy();

    const { onDone } = speak.mock.calls[0][1] as { onDone: () => void };
    await React.act(async () => onDone());
    expect(screen.getByRole('button')).not.toBeBusy();
  });

  test('stays playing when the first reading reports "stopped" after a second tap', async () => {
    await render(<SpeakButton text="Hello" />);
    await fireEvent.press(screen.getByRole('button'));
    await fireEvent.press(screen.getByRole('button'));

    await React.act(async () => callbacksOf(0).onStopped());
    expect(screen.getByRole('button')).toBeBusy();

    await React.act(async () => callbacksOf(1).onDone());
    expect(screen.getByRole('button')).not.toBeBusy();
  });

  test('stops showing playing when another reading takes over', async () => {
    await render(<SpeakButton text="Hello" />);
    await fireEvent.press(screen.getByRole('button'));
    await React.act(async () => {
      readAloud('Something else');
    });
    expect(screen.getByRole('button')).not.toBeBusy();
  });

  test('stops its own reading when it leaves the screen', async () => {
    const view = await render(<SpeakButton text="Hello" />);
    await fireEvent.press(screen.getByRole('button'));
    stop.mockClear();
    await view.unmount();
    expect(stop).toHaveBeenCalledTimes(1);
  });

  test('leaving the screen does not cut off someone else', async () => {
    const view = await render(<SpeakButton text="Hello" />);
    await fireEvent.press(screen.getByRole('button'));
    readAloud('Something else');
    stop.mockClear();
    await view.unmount();
    expect(stop).not.toHaveBeenCalled();
  });

  test('compact shows only the icon but keeps its label', async () => {
    await render(<SpeakButton text="Hello" compact />);
    expect(screen.queryByText(strings.speak.replay)).toBeNull();
    expect(screen.getByRole('button', { name: strings.speak.replay })).toBeTruthy();
  });
});
