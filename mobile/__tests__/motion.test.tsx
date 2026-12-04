import { act, render } from '@testing-library/react-native';
import { AccessibilityInfo, Animated } from 'react-native';

import { ListeningIndicator } from '../src/components';
import { useLoop } from '../src/theme/motion';

const ask = jest.spyOn(AccessibilityInfo, 'isReduceMotionEnabled');
const delay = jest.spyOn(Animated, 'delay');
const loop = jest.spyOn(Animated, 'loop');
const sequence = jest.spyOn(Animated, 'sequence');

beforeEach(() => {
  jest.clearAllMocks();
});

function Probe() {
  useLoop(true, 900, 240);
  return null;
}

test('the delay runs once, before the loop, not on every cycle', async () => {
  ask.mockResolvedValue(false);
  const view = await render(<Probe />);

  expect(loop).toHaveBeenCalledTimes(1);
  const delayStep = delay.mock.results[0].value;
  const looped = loop.mock.results[0].value;
  const [inner, outer] = sequence.mock.calls;
  // The looped part is the two timing steps only; the delay sits in front of the whole loop.
  expect(inner[0]).toHaveLength(2);
  expect(inner[0]).not.toContain(delayStep);
  expect(outer[0]).toEqual([delayStep, looped]);
  await view.unmount();
});

test('nothing moves before the setting is known', async () => {
  ask.mockReturnValue(new Promise<boolean>(() => {}));
  const view = await render(<Probe />);
  expect(loop).not.toHaveBeenCalled();
  await view.unmount();
});

test('nothing moves when the device asks for less motion', async () => {
  ask.mockResolvedValue(true);
  const view = await render(<Probe />);
  await act(async () => {});
  expect(loop).not.toHaveBeenCalled();
  await view.unmount();
});

test('every animated piece shares one question to the device', async () => {
  ask.mockResolvedValue(false);
  const view = await render(<ListeningIndicator />);
  expect(loop.mock.calls.length).toBeGreaterThan(1);
  expect(ask).toHaveBeenCalledTimes(1);
  await view.unmount();
});
