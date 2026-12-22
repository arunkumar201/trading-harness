/** Trading days are counted in whole days since 1970, on the calendar in India. */
export const DAY_SECONDS = 86_400;
const IST_OFFSET = 19_800;
/** 09:15 IST, in seconds after midnight UTC of the same date. */
const OPEN_UTC = 13_500;

/** 09:15 to 15:30. */
export const REGULAR_MINUTES = 375;
/** 09:15 to midnight. */
export const LIVE_MINUTES = 885;

const weekday = (day: number): number => (day + 4) % 7;
export const isTradingDay = (day: number): boolean => weekday(day) !== 0 && weekday(day) !== 6;
export const mondayOf = (day: number): number => day - ((day + 3) % 7);

export function previousTradingDay(day: number): number {
  let previous = day - 1;
  while (!isTradingDay(previous)) previous -= 1;
  return previous;
}

/** When the session opened, in Unix seconds. */
export const openTime = (day: number): number => day * DAY_SECONDS + OPEN_UTC;
/** Midnight UTC of the day, in Unix seconds, as daily bars are stamped. */
export const dayTime = (day: number): number => day * DAY_SECONDS;
export const isoDate = (day: number): string =>
  new Date(dayTime(day) * 1000).toISOString().slice(0, 10);

/** The session a moment belongs to: the last weekday that has reached 09:15 IST. Holidays are ignored. */
export function sessionAt(ms: number): number {
  const seconds = ms / 1000;
  const today = Math.floor((seconds + IST_OFFSET) / DAY_SECONDS);
  return isTradingDay(today) && seconds >= openTime(today) ? today : previousTradingDay(today);
}

export interface SessionClock {
  /** Minutes since 09:15, as a whole number. */
  minute: number;
  /** How much of that minute has passed, 0 to 1. */
  fraction: number;
  /** Unix milliseconds, never later than the end of the session's own date. */
  time: number;
}

/**
 * The sample market never closes, because people open this app in the evening and at weekends and
 * should still see prices move and orders fill. After 15:30 the session goes on to midnight. From
 * then until the next 09:15 prices still move, but time stands at the last minute of that date, so
 * a quote never falls on a day that has no session.
 */
export function clockAt(ms: number, session: number): SessionClock {
  const open = openTime(session) * 1000;
  const end = open + LIVE_MINUTES * 60_000 - 1;
  const time = Math.min(Math.max(ms, open), end);
  const minutes = (time - open) / 60_000;
  const minute = Math.floor(minutes);
  return { minute, fraction: minutes - minute, time };
}
