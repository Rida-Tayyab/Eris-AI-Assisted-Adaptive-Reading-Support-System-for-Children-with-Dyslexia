// The app's one voice: who hears that it is speaking, and the slowed reading for sound cues.
import * as Speech from 'expo-speech';

import { isReadingAloud, onReadingAloud, readAloud } from '../src/speech';

jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
const speak = jest.mocked(Speech.speak);

type Callbacks = { onDone: () => void };
const finish = (call: number) => (speak.mock.calls[call][1] as unknown as Callbacks).onDone();

beforeEach(() => speak.mockReset());

test('listeners hear when the app starts speaking, and when nothing is left to say', () => {
  const heard: boolean[] = [];
  const stop = onReadingAloud((speaking) => heard.push(speaking));

  readAloud('one');
  expect(isReadingAloud()).toBe(true);
  readAloud('two'); // replaces "one": still speaking, no "stopped" in between
  finish(0); // "one" reporting late changes nothing
  expect(isReadingAloud()).toBe(true);
  finish(1);
  expect(isReadingAloud()).toBe(false);

  expect(heard).toEqual([true, true, false]);
  stop();
  readAloud('three');
  expect(heard).toHaveLength(3);
  finish(2);
});

test('a reading stopped by its own stop function is over for the listeners too', () => {
  const heard: boolean[] = [];
  const unlisten = onReadingAloud((speaking) => heard.push(speaking));
  const end = jest.fn();

  readAloud('word', end)();

  expect(heard).toEqual([true, false]);
  expect(end).toHaveBeenCalledTimes(1);
  unlisten();
});

test('a slowed reading passes its rate; a normal one leaves the speed alone', () => {
  readAloud('mat', undefined, { rate: 0.5 });
  readAloud('mat');

  expect(speak.mock.calls[0][1]).toMatchObject({ rate: 0.5 });
  expect(speak.mock.calls[1][1]).not.toHaveProperty('rate');
  finish(1);
});
