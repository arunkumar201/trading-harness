import { TICK, at, nearestTick } from "../money";
import type { DayPlan } from "./history";
import type { Random } from "./random";
import { REGULAR_MINUTES } from "./session";

/** One session in one minute bars, from 09:15. Prices in paise. */
export interface MinuteBars {
  open: Int32Array;
  high: Int32Array;
  low: Int32Array;
  close: Int32Array;
  volume: Float64Array;
}

// The range of a random walk is about 1.6 times its end-to-end spread.
const RANGE_TO_SPREAD = 1.6;
const AFTER_HOURS_PULL = 0.02;
const AFTER_HOURS_VOLUME = 0.1;

function emptyBars(length: number): MinuteBars {
  return {
    open: new Int32Array(length),
    high: new Int32Array(length),
    low: new Int32Array(length),
    close: new Int32Array(length),
    volume: new Float64Array(length),
  };
}

/** A walk from the day's open to its close that touches the day's high and low and never passes them. */
function walk(day: DayPlan, random: Random): Float64Array {
  const step = (day.high - day.low) / RANGE_TO_SPREAD / Math.sqrt(REGULAR_MINUTES);
  const path = new Float64Array(REGULAR_MINUTES + 1);
  for (let i = 1; i <= REGULAR_MINUTES; i++) path[i] = at(path, i - 1) + random.gauss() * step;
  const drift = at(path, REGULAR_MINUTES);
  let peak = -Infinity;
  let trough = Infinity;
  for (let i = 0; i <= REGULAR_MINUTES; i++) {
    const share = i / REGULAR_MINUTES;
    const price = day.open + (day.close - day.open - drift) * share + at(path, i);
    path[i] = price;
    peak = Math.max(peak, price);
    trough = Math.min(trough, price);
  }
  const top = Math.max(day.open, day.close);
  const bottom = Math.min(day.open, day.close);
  // Only what lies outside the open and close is stretched, so both ends stay where they are.
  const up = peak > top ? (day.high - top) / (peak - top) : 0;
  const down = trough < bottom ? (bottom - day.low) / (bottom - trough) : 0;
  return path.map((price) => {
    if (price > top) return top + (price - top) * up;
    return price < bottom ? bottom - (bottom - price) * down : price;
  });
}

/** Busy at the open and the close, quiet at lunch. The minutes add up to the day exactly. */
function spreadVolume(bars: MinuteBars, total: number, random: Random): void {
  const weights = Float64Array.from({ length: REGULAR_MINUTES }, (_, i) => {
    const fromMiddle = (2 * i) / REGULAR_MINUTES - 1;
    return (0.6 + 1.6 * fromMiddle ** 2) * (0.5 + random.next());
  });
  const sum = weights.reduce((a, b) => a + b, 0);
  let reached = 0;
  let given = 0;
  for (let i = 0; i < REGULAR_MINUTES; i++) {
    reached += at(weights, i);
    const due = i === REGULAR_MINUTES - 1 ? total : Math.round((total * reached) / sum);
    bars.volume[i] = due - given;
    given = due;
  }
}

/**
 * Splits a day into minutes that add up to the same open, high, low, close and volume. Minutes past
 * 15:30 wander close to the day's close, so the next day's opening still makes sense.
 */
export function buildMinutes(day: DayPlan, random: Random, length = REGULAR_MINUTES): MinuteBars {
  const bars = emptyBars(length);
  const path = walk(day, random);
  const wick = (day.high - day.low) / 90;
  let peakAt = 0;
  let troughAt = 0;
  for (let i = 0; i < REGULAR_MINUTES; i++) {
    const open = nearestTick(at(path, i));
    const close = nearestTick(at(path, i + 1));
    const above = nearestTick(Math.max(open, close) + Math.abs(random.gauss()) * wick);
    const below = nearestTick(Math.min(open, close) - Math.abs(random.gauss()) * wick);
    bars.open[i] = open;
    bars.close[i] = close;
    bars.high[i] = Math.min(day.high, above);
    bars.low[i] = Math.max(day.low, below);
    if (at(bars.high, i) > at(bars.high, peakAt)) peakAt = i;
    if (at(bars.low, i) < at(bars.low, troughAt)) troughAt = i;
  }
  bars.high[peakAt] = day.high;
  bars.low[troughAt] = day.low;
  spreadVolume(bars, day.volume, random);

  const usual = (day.volume / REGULAR_MINUTES) * AFTER_HOURS_VOLUME;
  let price = day.close;
  for (let i = REGULAR_MINUTES; i < length; i++) {
    const open = nearestTick(price);
    price += AFTER_HOURS_PULL * (day.close - price) + random.gauss() * day.close * 0.0006;
    const close = nearestTick(price);
    bars.open[i] = open;
    bars.close[i] = close;
    bars.high[i] = Math.max(open, close) + (random.next() < 0.5 ? TICK : 0);
    bars.low[i] = Math.max(TICK, Math.min(open, close) - (random.next() < 0.5 ? TICK : 0));
    bars.volume[i] = Math.round(usual * (0.5 + random.next()));
  }
  return bars;
}
