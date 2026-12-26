import type { Timeframe } from "@/api/types";
import { IST, useDisplay } from "@/lib/display";

/** Bar times are Unix seconds. Quote times are Unix milliseconds. */
export const DAY = 86_400;
const IST_OFFSET = 19_800;

const STEP: Record<Timeframe, number> = {
  "1m": 60,
  "5m": 300,
  "15m": 900,
  "1h": 3600,
  "1d": DAY,
  "1w": 7 * DAY,
};

export const TIMEFRAME_LABEL: Record<Timeframe, string> = {
  "1m": "1m",
  "5m": "5m",
  "15m": "15m",
  "1h": "1h",
  "1d": "1D",
  "1w": "1W",
};

export const TIMEFRAME_NAME: Record<Timeframe, string> = {
  "1m": "1 minute",
  "5m": "5 minute",
  "15m": "15 minute",
  "1h": "1 hour",
  "1d": "daily",
  "1w": "weekly",
};

export const isIntraday = (timeframe: Timeframe): boolean =>
  timeframe !== "1d" && timeframe !== "1w";

/** The calendar day in India, written as midnight UTC of that day, as daily bars are. */
export const istDay = (ms: number): number => Math.floor((ms / 1000 + IST_OFFSET) / DAY) * DAY;

// Unix time began on a Thursday, three days after a Monday.
const mondayOf = (day: number): number => day - ((day / DAY + 3) % 7) * DAY;

/**
 * The start of the bar that a moment falls in, counted from a bar we already have. Counting from a
 * real bar keeps whatever start the backend uses: hourly bars may open at 09:15 or 09:00, and
 * weekly bars may carry the date of any day in their week.
 */
export function barTimeAt(ms: number, anchor: number, timeframe: Timeframe): number {
  const step = STEP[timeframe];
  if (timeframe === "1d") return istDay(ms);
  if (timeframe === "1w") return anchor + mondayOf(istDay(ms)) - mondayOf(anchor);
  return anchor + Math.floor((ms / 1000 - anchor) / step) * step;
}

/**
 * The chart library reads every time as UTC. Moving intraday bars by the IST offset puts its round
 * hours and day breaks where a person in India expects them. IST has no summer time, so the offset
 * never changes.
 */
export const toChartTime = (time: number, timeframe: Timeframe): number =>
  isIntraday(timeframe) ? time + IST_OFFSET : time;

const utc = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", ...options });

const YEAR = utc({ year: "numeric" });
const MONTH = utc({ month: "short" });
const DAY_OF_MONTH = utc({ day: "numeric" });
const CLOCK = utc({ hour: "2-digit", minute: "2-digit", hour12: false });
const FULL_DATE = utc({ weekday: "short", day: "numeric", month: "short", year: "numeric" });
const DATE_CLOCK = utc({
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

/** Order follows TickMarkType in lightweight-charts: year, month, day, time, time with seconds. */
const TICKS = [YEAR, MONTH, DAY_OF_MONTH, CLOCK, CLOCK];

/** The chart shows the exchange's time to everyone, and names it for a reader in another zone. */
const zoneNote = (): string => (useDisplay.getState().zone === IST ? "" : " IST");

/** Both take chart time, which already carries the IST offset. */
export const formatTick = (chartTime: number, type: number): string =>
  (TICKS[type] ?? CLOCK).format(chartTime * 1000);

export const formatCrosshairTime = (chartTime: number, timeframe: Timeframe): string =>
  isIntraday(timeframe)
    ? DATE_CLOCK.format(chartTime * 1000) + zoneNote()
    : FULL_DATE.format(chartTime * 1000);
