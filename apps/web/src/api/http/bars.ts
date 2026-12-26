import { isIndian, toKey } from "@/lib/instrument";
import { ApiError, type CallOptions } from "../client";
import type { Bar, BarCorrection, BarSeries, DataMeta, Timeframe } from "../types";
import {
  calendarDay,
  type Decode,
  isoInstant,
  list,
  number,
  object,
  oneOf,
  record,
  text,
} from "./decode";
import { badResponse } from "./errors";
import { dataMeta, stockKey } from "./market-shapes";
import type { Transport } from "./transport";

type Intraday = Exclude<Timeframe, "1d" | "1w">;

const DAY_SECONDS = 86_400;
const CHART_DAYS = 1100;
/** Enough history to scroll through without a slow first load. */
const INTRADAY_DAYS: Record<Intraday, number> = { "1m": 5, "5m": 20, "15m": 60, "1h": 180 };

const inSeconds =
  (decode: Decode<number>): Decode<number> =>
  (value, path) =>
    Math.floor(decode(value, path) / 1000);
const daySeconds = inSeconds(calendarDay);
const instantSeconds = inSeconds(isoInstant);

const prices = object<Omit<Bar, "time">>({
  open: number,
  high: number,
  low: number,
  close: number,
  volume: number,
});

const dailyBar: Decode<Bar> = (value, path) => ({
  time: daySeconds(record(value, path).date, `${path}.date`),
  ...prices(value, path),
});

const intradayBar: Decode<Bar> = (value, path) => ({
  time: instantSeconds(record(value, path).time, `${path}.time`),
  ...prices(value, path),
});

/** The data of a `bar.corrected` event of the price stream. */
export const barCorrection = object<BarCorrection>({
  symbol: stockKey,
  interval: oneOf(["1m"]),
  bar: intradayBar,
});

interface RawSeries {
  symbol: string;
  bars: Bar[];
  meta: DataMeta;
  label: string | undefined;
}

/** Only bars that are not the stored ones have it. */
const optionalText: Decode<string | undefined> = (value, path) =>
  value === undefined || value === null ? undefined : text(value, path);

const series = (bar: Decode<Bar>) =>
  object<RawSeries>({ symbol: stockKey, bars: list(bar), meta: dataMeta, label: optionalText });
const dailySeries = series(dailyBar);
const intradaySeries = series(intradayBar);

const barsPath = (symbol: string, days: number) =>
  `/api/v1/market/bars/${encodeURIComponent(symbol)}?days=${days}`;

/** Charts fail on bars out of order or twice, so put them right here. The later copy wins. */
function inOrder(bars: Bar[]): Bar[] {
  const byTime = new Map(bars.map((bar) => [bar.time, bar]));
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

function checked(raw: RawSeries, symbol: string): RawSeries {
  // One stock's prices under another's name is worse than no chart.
  if (raw.symbol !== toKey(symbol)) throw badResponse(200, "symbol");
  return { symbol, bars: inOrder(raw.bars), meta: raw.meta, label: raw.label };
}

/** Joins daily bars into ISO weeks. Each bar's time is midnight UTC of its Monday. */
export function toWeekly(daily: readonly Bar[]): Bar[] {
  const weeks: Bar[] = [];
  for (const bar of daily) {
    const weekday = (new Date(bar.time * 1000).getUTCDay() + 6) % 7;
    const monday = bar.time - weekday * DAY_SECONDS;
    const week = weeks.at(-1);
    if (week?.time !== monday) {
      weeks.push({ ...bar, time: monday });
      continue;
    }
    week.high = Math.max(week.high, bar.high);
    week.low = Math.min(week.low, bar.low);
    week.close = bar.close;
    week.volume += bar.volume;
  }
  return weeks;
}

export async function fetchDaily(
  transport: Transport,
  symbol: string,
  days: number,
  { signal, backup = false }: CallOptions & { backup?: boolean } = {},
): Promise<RawSeries> {
  const path = `${barsPath(symbol, days)}${backup ? "&backup=true" : ""}`;
  return checked(await transport.json(path, dailySeries, { signal }), symbol);
}

const NO_INTERVALS = "bar intervals";
/** With a status that says "not there", so that nobody waits for a second try. */
const unsupported = (timeframe: Intraday) =>
  new ApiError(
    "unsupported_timeframe",
    `There are no ${timeframe} prices here yet. Choose 1d or 1w.`,
    404,
  );

async function fetchIntraday(
  transport: Transport,
  symbol: string,
  timeframe: Intraday,
  { signal }: CallOptions,
): Promise<RawSeries> {
  // A US share has daily prices only.
  if (transport.isMissing(NO_INTERVALS) || !isIndian(symbol)) throw unsupported(timeframe);
  const path = `${barsPath(symbol, INTRADAY_DAYS[timeframe])}&interval=${timeframe}`;
  // A backend that doesn't know `interval` ignores it and sends daily bars. Only the echo tells.
  const decode: Decode<RawSeries | null> = (value, at) => {
    const { interval } = record(value, at);
    if (interval === undefined || interval === null) transport.markMissing(NO_INTERVALS);
    return interval === timeframe ? intradaySeries(value, at) : null;
  };
  const raw = await transport.json(path, decode, { signal }).catch((error: unknown) => {
    // It knows intervals but runs without a live feed. An unknown stock is another 404.
    if (error instanceof ApiError && error.code === "not_found") return null;
    throw error;
  });
  if (!raw) throw unsupported(timeframe);
  return checked(raw, symbol);
}

export async function fetchBars(
  transport: Transport,
  symbol: string,
  timeframe: Timeframe,
  options: CallOptions = {},
): Promise<BarSeries> {
  if (timeframe !== "1d" && timeframe !== "1w") {
    return { ...(await fetchIntraday(transport, symbol, timeframe, options)), timeframe };
  }
  // Only the chart may show the owner's backup prices, for a stock with none stored.
  const daily = await fetchDaily(transport, symbol, CHART_DAYS, { ...options, backup: true });
  const bars = timeframe === "1w" ? toWeekly(daily.bars) : daily.bars;
  return { ...daily, bars, timeframe };
}
