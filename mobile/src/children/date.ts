// Days as the form keeps them: YYYY-MM-DD texts, in this device's time zone.

const two = (n: number) => String(n).padStart(2, '0');

/** The date on this device (toISOString would give the date in UTC). */
export const isoDay = (date: Date) =>
  `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;

export function fromIsoDay(day: string) {
  const [year, month, date] = day.split('-').map(Number);
  return new Date(year, month - 1, date);
}

/** What both versions of DateField take (the phone one and the web one). */
export type DateFieldProps = {
  label: string;
  /** YYYY-MM-DD, or '' while nothing is picked. */
  value: string;
  /** The first day on offer, YYYY-MM-DD. The last is today. */
  earliest: string;
  /** Shown while nothing is picked; the web's date input has its own. */
  placeholder: string;
  onChange: (day: string) => void;
};
