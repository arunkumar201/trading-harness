import type { Bar, Timeframe } from "../../types";
import { at, toRupees } from "../money";
import type { SampleMarket } from "./market";
import type { MinuteBars } from "./minutes";
import { dayTime, mondayOf, openTime, REGULAR_MINUTES } from "./session";

type Intraday = Exclude<Timeframe, "1d" | "1w">;

/** Minutes in a bar, and how many sessions of them a chart gets. */
const INTRADAY: Record<Intraday, { minutes: number; sessions: number }> = {
  "1m": { minutes: 1, sessions: 5 },
  "5m": { minutes: 5, sessions: 20 },
  "15m": { minutes: 15, sessions: 40 },
  "1h": { minutes: 60, sessions: 120 },
};

const isIntraday = (timeframe: Timeframe): timeframe is Intraday => timeframe in INTRADAY;

/** Joins bars `from` up to, not including, `to` into one. Every timeframe is made this way. */
function join(source: MinuteBars, from: number, to: number, time: number): Bar {
  let high = -Infinity;
  let low = Infinity;
  let volume = 0;
  for (let i = from; i < to; i++) {
    high = Math.max(high, at(source.high, i));
    low = Math.min(low, at(source.low, i));
    volume += at(source.volume, i);
  }
  return {
    time,
    open: toRupees(at(source.open, from)),
    high: toRupees(high),
    low: toRupees(low),
    close: toRupees(at(source.close, to - 1)),
    volume,
  };
}

/** Bars are counted from 09:15, so an hourly bar starts at 09:15, 10:15 and so on. */
function sessionBars(source: MinuteBars, count: number, day: number, minutes: number): Bar[] {
  const bars: Bar[] = [];
  for (let from = 0; from < count; from += minutes) {
    bars.push(join(source, from, Math.min(from + minutes, count), openTime(day) + from * 60));
  }
  return bars;
}

export function dailyBars(market: SampleMarket, symbol: string): Bar[] {
  const series = market.daily(symbol);
  const bars = Array.from(market.days, (day, i) => join(series, i, i + 1, dayTime(day)));
  const today = market.today(symbol);
  bars.push(join(today.bars, 0, today.count, dayTime(market.session)));
  return bars;
}

function weeklyBars(market: SampleMarket, symbol: string): Bar[] {
  const weeks: Bar[] = [];
  for (const bar of dailyBars(market, symbol)) {
    const time = dayTime(mondayOf(bar.time / dayTime(1)));
    const week = weeks.at(-1);
    if (week?.time !== time) {
      weeks.push({ ...bar, time });
      continue;
    }
    week.high = Math.max(week.high, bar.high);
    week.low = Math.min(week.low, bar.low);
    week.close = bar.close;
    week.volume += bar.volume;
  }
  return weeks;
}

export function barsFor(market: SampleMarket, symbol: string, timeframe: Timeframe): Bar[] {
  if (timeframe === "1d") return dailyBars(market, symbol);
  if (timeframe === "1w") return weeklyBars(market, symbol);
  if (!isIntraday(timeframe)) return [];
  const { minutes, sessions } = INTRADAY[timeframe];
  const bars: Bar[] = [];
  for (let i = Math.max(0, market.days.length - sessions + 1); i < market.days.length; i++) {
    const past = market.minutesOf(symbol, i);
    bars.push(...sessionBars(past, REGULAR_MINUTES, at(market.days, i), minutes));
  }
  const today = market.today(symbol);
  bars.push(...sessionBars(today.bars, today.count, market.session, minutes));
  return bars;
}
