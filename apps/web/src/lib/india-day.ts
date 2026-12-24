const IST_OFFSET_MS = 5.5 * 3_600_000;
const DAY_MS = 86_400_000;

/** The day in India at this moment, as YYYY-MM-DD, or some days after it. */
export const indiaDay = (at: number, after = 0): string =>
  new Date(at + IST_OFFSET_MS + after * DAY_MS).toISOString().slice(0, 10);

/** A time such as 18:00 on that day in India, in Unix ms. */
export const indiaTime = (day: string, time: string): number =>
  Date.parse(`${day}T${time}:00+05:30`);

/** 0 is Monday, as the backend counts. */
export const weekdayOf = (day: string): number => (new Date(day).getUTCDay() + 6) % 7;
