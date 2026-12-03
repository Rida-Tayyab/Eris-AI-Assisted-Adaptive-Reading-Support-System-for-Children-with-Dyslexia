import { GRADES, MAX_CHILD_AGE_YEARS } from '../src/api/limits';
import { type ChildDraft, checkChild } from '../src/children/form';

const today = new Date(2026, 4, 10); // 10 May 2026, local time
const draft: ChildDraft = { name: ' Ali ', birthDate: '2018-05-01', grade: 2, consentAudio: true };
const check = (change: Partial<ChildDraft>) => checkChild({ ...draft, ...change }, today);

test('a filled-in form becomes the child to send', () => {
  expect(check({})).toEqual({
    child: { display_name: 'Ali', birth_date: '2018-05-01', grade: 2, consent_audio: true },
  });
});

test.each(['', '   '])('a name is required (%j)', (name) => {
  expect(check({ name })).toEqual({ errors: { name: 'required' } });
});

test.each([...GRADES])('grade %i is on the list', (grade) => {
  expect(check({ grade }).child?.grade).toBe(grade);
});

test.each([null, 0, Math.max(...GRADES) + 1, 2.5])('grade %s is refused', (grade) => {
  expect(check({ grade })).toEqual({ errors: { grade: 'required' } });
});

test.each(['2026-05-11', '2027-01-01'])('%s is in the future', (birthDate) => {
  expect(check({ birthDate })).toEqual({ errors: { birthDate: 'future' } });
});

test('today is not in the future', () => {
  expect(check({ birthDate: '2026-05-10' }).child).toBeDefined();
});

const oldestYear = today.getFullYear() - MAX_CHILD_AGE_YEARS;

test.each(['0001-01-01', '1900-01-01', `${oldestYear}-05-09`])('%s is too long ago', (birthDate) => {
  expect(check({ birthDate })).toEqual({ errors: { birthDate: 'tooOld' } });
});

test('the earliest allowed day is accepted', () => {
  expect(check({ birthDate: `${oldestYear}-05-10` }).child).toBeDefined();
});

test('a leap day is a real date', () => {
  expect(check({ birthDate: '2020-02-29' }).child).toBeDefined();
});

test.each(['', '01-05-2018', '2018-5-1', '2019-02-29', '2018-04-31', '2018-13-01', 'yesterday'])(
  '%j is not a date',
  (birthDate) => {
    expect(check({ birthDate })).toEqual({ errors: { birthDate: 'invalid' } });
  },
);
