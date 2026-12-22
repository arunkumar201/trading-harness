import { tickerOf } from "@/lib/instrument";
import { TICK, at, nearestTick } from "../money";
import type { SampleInstrument } from "./instruments";
import { createRandom, type Random } from "./random";
import { isTradingDay, previousTradingDay } from "./session";

/** Completed sessions, oldest first. Prices in paise. Every array lines up with `days`. */
export interface DailySeries {
  open: Int32Array;
  high: Int32Array;
  low: Int32Array;
  close: Int32Array;
  volume: Float64Array;
}

export interface DayPlan {
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface MarketHistory {
  days: Int32Array;
  series: ReadonlyMap<string, DailySeries>;
  /** What the current session will do by 15:30. Never shown before it has happened. */
  plans: ReadonlyMap<string, DayPlan>;
}

/** About three years. */
export const HISTORY_SESSIONS = 756;

// 3 January 2022. Every history grows from one fixed day, so a past day looks the same tomorrow.
const FIRST_DAY = 18_995;
const MIN_CALENDAR_DAYS = 1_200;

const DRIFT = 0.0002;
const MARKET_VOLATILITY = 0.007;
const SECTOR_VOLATILITY = 0.005;
/** Pulls a price back towards its trend, slowly, so three years of chance can't end somewhere silly. */
const PULL = 0.003;
const MAX_DAILY_MOVE = 0.09;
/** Eight hundred crore rupees a day. */
const TYPICAL_TURNOVER_PAISE = 800_000_000_000;

/** How far a BSE price usually is from the NSE one, as a fraction of it. */
const BSE_SPREAD = 0.0002;
/** What BSE trades of a stock, as a share of the volume on NSE. */
export const BSE_VOLUME = 0.05;

const clamp = (value: number, limit: number) => Math.max(-limit, Math.min(limit, value));

function factor(random: Random, volatility: number, length: number): Float64Array {
  return Float64Array.from({ length }, () => random.gauss() * volatility);
}

function sessionsUpTo(last: number): number[] {
  const days: number[] = [];
  for (let day = Math.min(FIRST_DAY, last - MIN_CALENDAR_DAYS); day <= last; day++) {
    if (isTradingDay(day)) days.push(day);
  }
  return days;
}

/** Every session up to the current one, which is the last. */
function buildSymbol(
  instrument: SampleInstrument,
  shared: (index: number) => number,
  sessions: number,
  seed: number,
): DailySeries {
  const random = createRandom(seed, "daily", instrument.symbol);
  const series: DailySeries = {
    open: new Int32Array(sessions),
    high: new Int32Array(sessions),
    low: new Int32Array(sessions),
    close: new Int32Array(sessions),
    volume: new Float64Array(sessions),
  };
  const usualVolume = TYPICAL_TURNOVER_PAISE / (instrument.price * 100);
  const beta = 0.8 + random.next() * 0.5;
  let trend = Math.log(instrument.price * 100);
  let previous = nearestTick(instrument.price * 100);

  for (let i = 0; i < sessions; i++) {
    trend += DRIFT;
    const own = random.gauss() * instrument.volatility;
    const pull = PULL * (trend - Math.log(previous));
    const move = clamp(DRIFT + beta * shared(i) + own + pull, MAX_DAILY_MOVE);
    const gap = move * 0.3 + random.gauss() * 0.002;
    const open = nearestTick(previous * Math.exp(gap));
    const close = nearestTick(previous * Math.exp(move));
    const reach = () => (0.15 + Math.abs(random.gauss()) * 0.6) * instrument.volatility;
    const high = nearestTick(Math.max(open, close) * (1 + reach())) + TICK;
    const low = Math.max(TICK, nearestTick(Math.min(open, close) * (1 - reach())) - TICK);
    const busy = Math.exp(random.gauss() * 0.3) * (1 + 12 * Math.abs(move));
    series.open[i] = open;
    series.high[i] = high;
    series.low[i] = low;
    series.close[i] = close;
    series.volume[i] = Math.round(usualVolume * busy);
    previous = close;
  }
  return series;
}

/**
 * The same company on BSE. A whole day moves up or down by a few ticks, so its bars keep their shape
 * and still add up in every timeframe.
 */
function onBse(nse: DailySeries, random: Random): DailySeries {
  const shifts = nse.close.map(
    (close) => Math.round((random.gauss() * BSE_SPREAD * close) / TICK) * TICK,
  );
  const shifted = (prices: Int32Array) => prices.map((price, i) => price + at(shifts, i));
  return {
    open: shifted(nse.open),
    high: shifted(nse.high),
    low: shifted(nse.low),
    close: shifted(nse.close),
    volume: nse.volume.map((shares) =>
      Math.ceil(shares * BSE_VOLUME * Math.exp(random.gauss() * 0.3)),
    ),
  };
}

function split(series: DailySeries): { series: DailySeries; plan: DayPlan } {
  const last = series.close.length - 1;
  const plan = {
    open: at(series.open, last),
    high: at(series.high, last),
    low: at(series.low, last),
    close: at(series.close, last),
    volume: at(series.volume, last),
  };
  const from = Math.max(0, last - HISTORY_SESSIONS);
  return {
    plan,
    series: {
      open: series.open.slice(from, last),
      high: series.high.slice(from, last),
      low: series.low.slice(from, last),
      close: series.close.slice(from, last),
      volume: series.volume.slice(from, last),
    },
  };
}

/** The daily history before `session`, and the plan for `session` itself. */
export function buildHistory(
  instruments: readonly SampleInstrument[],
  session: number,
  seed: number,
): MarketHistory {
  const days = sessionsUpTo(session);
  const market = factor(createRandom(seed, "market"), MARKET_VOLATILITY, days.length);
  const sectors = new Map<string, Float64Array>();
  const series = new Map<string, DailySeries>();
  const plans = new Map<string, DayPlan>();

  const all = new Map<string, DailySeries>();
  for (const instrument of instruments) {
    const { symbol, exchange } = instrument;
    const nse = all.get(tickerOf(symbol));
    if (exchange === "BSE" && nse) {
      all.set(symbol, onBse(nse, createRandom(seed, "daily", symbol)));
      continue;
    }
    let sector = sectors.get(instrument.sector);
    if (!sector) {
      sector = factor(
        createRandom(seed, "sector", instrument.sector),
        SECTOR_VOLATILITY,
        days.length,
      );
      sectors.set(instrument.sector, sector);
    }
    const moves = sector;
    all.set(
      symbol,
      buildSymbol(instrument, (i) => at(market, i) + at(moves, i), days.length, seed),
    );
  }
  for (const [symbol, whole] of all) {
    const built = split(whole);
    series.set(symbol, built.series);
    plans.set(symbol, built.plan);
  }
  const completed = days.filter((day) => day <= previousTradingDay(session));
  return { days: Int32Array.from(completed.slice(-HISTORY_SESSIONS)), series, plans };
}
