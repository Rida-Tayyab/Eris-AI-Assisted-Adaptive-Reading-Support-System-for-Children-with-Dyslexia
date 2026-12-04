// The checks on the "add a child" form. Pure logic: no UI and no calls.
import { GRADES, MAX_CHILD_AGE_YEARS } from '../api/limits';
import type { NewChild } from '../api/provisional';
import { isoDay } from './date';

export type ChildDraft = {
  name: string;
  /** YYYY-MM-DD, or '' until picked. */
  birthDate: string;
  grade: number | null;
  consentAudio: boolean;
};

export type ChildErrors = {
  name?: 'required';
  birthDate?: 'invalid' | 'future' | 'tooOld';
  grade?: 'required';
};

export const EMPTY_DRAFT: ChildDraft = {
  name: '',
  birthDate: '',
  grade: null,
  consentAudio: false,
};

/** The earliest birth date accepted: the oldest age allowed, counted back from today. */
export const earliestBirthDay = (today = new Date()) =>
  isoDay(new Date(today.getFullYear() - MAX_CHILD_AGE_YEARS, today.getMonth(), today.getDate()));

/** False for anything that is not a real YYYY-MM-DD day, such as 2019-02-30. */
function isRealDay(text: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return false;
  const date = new Date(`${text}T00:00:00Z`);
  // A day past the end of its month is either refused or rolled into the next one.
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(text);
}

/** The child to send to the backend, or what has to be put right first. */
export function checkChild(
  draft: ChildDraft,
  today = new Date(),
): { child: NewChild; errors?: never } | { child?: never; errors: ChildErrors } {
  const name = draft.name.trim();
  const birthDate = draft.birthDate.trim();
  const { grade, consentAudio } = draft;
  const errors: ChildErrors = {};

  if (!name) errors.name = 'required';
  if (!isRealDay(birthDate)) errors.birthDate = 'invalid';
  // Same-shaped YYYY-MM-DD texts sort in date order.
  else if (birthDate > isoDay(today)) errors.birthDate = 'future';
  else if (birthDate < earliestBirthDay(today)) errors.birthDate = 'tooOld';
  if (grade === null || !GRADES.includes(grade)) errors.grade = 'required';

  if (grade === null || Object.keys(errors).length > 0) return { errors };
  return { child: { display_name: name, birth_date: birthDate, grade, consent_audio: consentAudio } };
}
