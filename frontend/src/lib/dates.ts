/** Calendar dates as YYYY-MM-DD strings, in the phone's own time zone. */
export function isoToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
/** Monday = 0. */
export const weekdayOf = (iso: string) => (new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7;
export const weekFrom = (monday: string) =>
  Array.from({ length: 7 }, (_, n) =>
    new Date(Date.parse(`${monday}T12:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10)
  );

export function shortDateTime(iso: string, locale: string): string {
  return new Date(iso).toLocaleString(locale === 'ur' ? 'ur-PK-u-nu-latn' : 'en-GB', {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone: 'Asia/Karachi'
  });
}
