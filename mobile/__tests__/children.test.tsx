// The child select and create screens, on the real routes and the fake API (until ASM-13).
import { router } from 'expo-router';
import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import * as api from '../src/api/client';
import { FAKE_CHILDREN } from '../src/api/fake';
import { SPLASH_MS } from '../src/splash';
import { strings } from '../src/strings';

jest.mock('../src/api/config', () => ({
  ...jest.requireActual('../src/api/config'),
  FAKE_API: true,
}));
jest.mock('expo-speech', () => ({ speak: jest.fn(), stop: jest.fn() }));
// The routes include the root layout, which loads the fonts. Jest cannot load them.
jest.mock('expo-font', () => ({ useFonts: () => [true, null] }));
// The pickers are drawn by the phone, so stand-ins take their place: plain views that keep the
// props, which lets a test "pick" by firing valueChange.
jest.mock('@react-native-community/datetimepicker', () => jest.requireActual('react-native').View);
jest.mock('@react-native-picker/picker', () => {
  const { View } = jest.requireActual('react-native');
  return { Picker: Object.assign(View.bind(null), { Item: () => null }) };
});

const [newChild, assessedChild] = FAKE_CHILDREN;
const card = (child: { display_name: string; grade: number }) =>
  strings.children.card(child.display_name, child.grade);

const press = async (name: string) => fireEvent.press(await screen.findByRole('button', { name }));
const type = (label: string, value: string) =>
  fireEvent.changeText(screen.getByLabelText(label), value);

const { childForm } = strings;
const BIRTH_DATE = new Date(2019, 2, 20);

async function pickBirthDate() {
  await press(childForm.birthDate);
  await fireEvent(screen.getByTestId('date-picker'), 'valueChange', {}, BIRTH_DATE);
}

const pickGrade = (grade: number | string) =>
  fireEvent(screen.getByTestId('grade-picker'), 'valueChange', grade);

async function fillForm(name: string) {
  await type(childForm.name, name);
  await pickBirthDate();
  await pickGrade(1);
}

/** The first screen of an assessment. */
const assessmentStarted = () => screen.findByTestId('screen-mic_check');

afterEach(() => jest.restoreAllMocks());

test('the logo page opens the list of children by itself, with no Back button', async () => {
  const app = await renderRouter('app');

  expect(
    await screen.findByRole('button', { name: card(newChild) }, { timeout: SPLASH_MS * 3 }),
  ).toBeTruthy();
  expect(screen.queryByRole('button', { name: strings.actions.back })).toBeNull();
  expect(screen.getByRole('button', { name: card(assessedChild) })).toBeTruthy();
  expect(app.getPathname()).toBe('/children');
});

test('a child without an assessment goes to the assessment', async () => {
  const app = await renderRouter('app', { initialUrl: '/children' });

  await press(card(newChild));

  expect(await assessmentStarted()).toBeTruthy();
  expect(app.getPathname()).toBe(`/assessment/${newChild.id}`);
});

test('a child with a finished assessment goes to the result screen', async () => {
  const app = await renderRouter('app', { initialUrl: '/children' });

  await press(card(assessedChild));

  expect(await screen.findByText(strings.result.title)).toBeTruthy();
  expect(app.getPathname()).toBe(`/result/${assessedChild.id}`);
});

test('a new child goes to the assessment, and is in the list on the way back', async () => {
  const create = jest.spyOn(api, 'createChild');
  const app = await renderRouter('app', { initialUrl: '/children' });
  await press(strings.children.add);

  await fillForm('Noor');
  await fireEvent(screen.getByLabelText(strings.childForm.consent), 'valueChange', true);
  await press(strings.childForm.save);

  expect(await assessmentStarted()).toBeTruthy();
  expect(create).toHaveBeenCalledWith({
    display_name: 'Noor',
    birth_date: '2019-03-20',
    grade: 1,
    consent_audio: true,
  });
  const { id } = await create.mock.results[0].value;
  expect(app.getPathname()).toBe(`/assessment/${id}`);

  // The assessment has no back button of its own: this is the browser's or phone's back.
  await act(async () => router.back());
  const added = card({ display_name: 'Noor', grade: 1 });
  expect(await screen.findByRole('button', { name: added })).toBeTruthy();
  expect(app.getPathname()).toBe('/children');
});

test('consent to save recordings is off unless switched on', async () => {
  const create = jest.spyOn(api, 'createChild');
  await renderRouter('app', { initialUrl: '/children/new' });

  await fillForm('Zara');
  await press(strings.childForm.save);

  expect(create).toHaveBeenCalledWith(expect.objectContaining({ consent_audio: false }));
});

test('a form with problems says what they are and sends nothing', async () => {
  const create = jest.spyOn(api, 'createChild');
  const app = await renderRouter('app', { initialUrl: '/children/new' });
  const { errors } = strings.childForm;

  await press(strings.childForm.save);

  expect(screen.getByText(errors.name.required)).toBeTruthy();
  expect(screen.getByText(errors.birthDate.invalid)).toBeTruthy();
  expect(screen.getByText(errors.grade.required)).toBeTruthy();

  await pickBirthDate();
  expect(screen.queryByText(errors.birthDate.invalid)).toBeNull();
  expect(screen.getByText(BIRTH_DATE.toLocaleDateString())).toBeTruthy();
  await press(strings.childForm.save);

  expect(create).not.toHaveBeenCalled();
  expect(app.getPathname()).toBe('/children/new');
});

test('the date picker stops at today', async () => {
  await renderRouter('app', { initialUrl: '/children/new' });

  await press(childForm.birthDate);

  const { maximumDate } = screen.getByTestId('date-picker').props;
  expect(maximumDate.toDateString()).toBe(new Date().toDateString());
});

test('going back to "choose a grade" leaves no grade picked', async () => {
  const create = jest.spyOn(api, 'createChild');
  await renderRouter('app', { initialUrl: '/children/new' });
  await fillForm('Ria');

  await pickGrade(0);
  await press(childForm.save);

  expect(screen.getByText(childForm.errors.grade.required)).toBeTruthy();
  expect(create).not.toHaveBeenCalled();
});

test('tapping save twice adds one child', async () => {
  let finishSaving = () => {};
  const create = jest.spyOn(api, 'createChild').mockImplementation(
    (child) => new Promise((resolve) => (finishSaving = () => resolve({ ...child, id: 99 }))),
  );
  const app = await renderRouter('app', { initialUrl: '/children/new' });
  await fillForm('Hana');

  await press(strings.childForm.save);
  await fireEvent.press(screen.getByRole('button', { name: strings.childForm.saving }));
  await act(async () => finishSaving());

  expect(create).toHaveBeenCalledTimes(1);
  expect(app.getPathname()).toBe('/assessment/99');
});

test('a save that does not go through keeps what was typed', async () => {
  jest.spyOn(api, 'createChild').mockRejectedValueOnce(new api.ApiError(0, 'network_error', 'x'));
  const app = await renderRouter('app', { initialUrl: '/children/new' });
  await fillForm('Omar');

  await press(strings.childForm.save);

  expect(await screen.findByText(strings.childForm.saveProblem)).toBeTruthy();
  expect(screen.getByLabelText(strings.childForm.name).props.value).toBe('Omar');

  await press(strings.childForm.save);
  expect(await assessmentStarted()).toBeTruthy();
  expect(app.getPathname()).toMatch(/^\/assessment\/\d+$/);
});

test('a list that cannot be loaded can be asked for again', async () => {
  jest.spyOn(api, 'listChildren').mockRejectedValueOnce(new api.ApiError(404, 'http_error', 'x'));
  await renderRouter('app', { initialUrl: '/children' });

  expect(await screen.findByText(strings.children.problem.load)).toBeTruthy();
  await press(strings.actions.retry);

  expect(await screen.findByRole('button', { name: card(newChild) })).toBeTruthy();
  expect(screen.queryByText(strings.children.problem.load)).toBeNull();
});

test('stays on the list when a child cannot be opened', async () => {
  jest.spyOn(api, 'getChild').mockRejectedValueOnce(new api.ApiError(0, 'timeout', 'x'));
  const app = await renderRouter('app', { initialUrl: '/children' });

  await press(card(newChild));

  expect(await screen.findByText(strings.children.problem.open)).toBeTruthy();
  expect(app.getPathname()).toBe('/children');

  await press(card(newChild));
  expect(await assessmentStarted()).toBeTruthy();
});

test('tapping a child twice opens one screen', async () => {
  let reply = () => {};
  const get = jest.spyOn(api, 'getChild').mockImplementation(
    () => new Promise((resolve) => (reply = () => resolve(newChild))),
  );
  const app = await renderRouter('app', { initialUrl: '/children' });

  await press(card(newChild));
  await press(card(assessedChild));
  await act(async () => reply());

  expect(get).toHaveBeenCalledTimes(1);
  expect(app.getPathname()).toBe(`/assessment/${newChild.id}`);
});

test('the fake API remembers that an assessment has finished', async () => {
  // A child of its own: earlier tests leave an assessment open for the sample ones.
  const { id } = await api.createChild({ ...newChild, display_name: 'Ben' });
  const { session_id } = await api.startSession(id);
  expect((await api.getChild(id)).has_assessment).toBe(false);

  await api.finish(session_id);

  expect((await api.getChild(id)).has_assessment).toBe(true);
});
