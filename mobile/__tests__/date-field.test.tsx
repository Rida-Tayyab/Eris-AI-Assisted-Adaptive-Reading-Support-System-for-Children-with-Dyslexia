// The phone version of the date field, with a stand-in for the picker the phone draws.
import { fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { Platform } from 'react-native';

import { DateField } from '../src/components/DateField';
import { strings } from '../src/strings';

jest.mock('@react-native-community/datetimepicker', () => jest.requireActual('react-native').View);

function Form() {
  const [value, setValue] = useState('');
  return (
    <DateField label="Born" placeholder="Pick" value={value} earliest="2008-05-10" onChange={setValue} />
  );
}

const day = new Date(2019, 2, 20);
const field = () => screen.getByRole('button', { name: 'Born' });
const change = (date: Date) => fireEvent(screen.getByTestId('date-picker'), 'valueChange', {}, date);

async function openPicker(os: 'ios' | 'android') {
  jest.replaceProperty(Platform, 'OS', os);
  await render(<Form />);
  await fireEvent.press(field());
}

afterEach(() => jest.restoreAllMocks());

test('the picker offers days from the earliest one to today', async () => {
  await openPicker('ios');

  const { minimumDate, maximumDate } = screen.getByTestId('date-picker').props;
  expect(minimumDate).toEqual(new Date(2008, 4, 10));
  expect(maximumDate.toDateString()).toBe(new Date().toDateString());
});

test('the iOS calendar stays open through changes, until Done', async () => {
  await openPicker('ios');

  await change(new Date(2019, 11, 3)); // such as only the year being changed
  await change(day);

  expect(screen.getByTestId('date-picker')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: strings.actions.done }));
  expect(screen.queryByTestId('date-picker')).toBeNull();
  expect(screen.getByText(day.toLocaleDateString())).toBeTruthy();
});

test('the Android dialog closes once a day is confirmed, and has no Done button', async () => {
  await openPicker('android');
  expect(screen.queryByRole('button', { name: strings.actions.done })).toBeNull();

  await change(day);

  expect(screen.queryByTestId('date-picker')).toBeNull();
  expect(screen.getByText(day.toLocaleDateString())).toBeTruthy();
});
