import type { Bar, Timeframe } from "@/api/types";

import { barTimeAt, isIntraday, istDay } from "../time";
import { isWholeDay, type Drawing, type Point } from "./drawing";

/** A point as the chart needs it: the number of its bar instead of its time. */
interface Spot {
  index: number;
  price: number;
}

export type Shape =
  { kind: "level"; price: number } | { kind: "trend" | "range"; from: Spot; to: Spot };

/** The number of the first bar at or after `time`. The number of bars when there is none. */
function firstFrom(time: number, bars: readonly Bar[]): number {
  let low = 0;
  let high = bars.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if ((bars[middle]?.time ?? Infinity) < time) low = middle + 1;
    else high = middle;
  }
  return low;
}

/**
 * The bar that a saved time belongs to on this timeframe, also when it was drawn on another one.
 * -1 when it is before the loaded bars, and the number of bars when it is after them.
 */
export function barIndexAt(time: number, bars: readonly Bar[], timeframe: Timeframe): number {
  const first = bars[0];
  if (!first) return -1;
  // A day drawn on daily bars is that day's first bar here, also on the first day loaded.
  if (isIntraday(timeframe) && isWholeDay(time) && time === istDay(first.time * 1000)) return 0;
  const start = barTimeAt(time * 1000, first.time, timeframe);
  return start < first.time ? -1 : firstFrom(start, bars);
}

/**
 * Where a drawing goes among these bars, or null when it can't be shown truthfully. A trend line
 * needs both its points, since a guessed end would change its slope. A range is cut at the edge.
 */
export function shapeOf(
  drawing: Drawing,
  bars: readonly Bar[],
  timeframe: Timeframe,
): Shape | null {
  if (!bars.length) return null;
  if (drawing.kind === "level") return { kind: "level", price: drawing.price };
  const { kind, from, to } = drawing;
  const a = barIndexAt(from.time, bars, timeframe);
  const b = barIndexAt(to.time, bars, timeframe);
  const inside = (index: number) => index >= 0 && index < bars.length;
  if (kind === "trend" && !(inside(a) && inside(b))) return null;
  if (!inside(a) && !inside(b) && a === b) return null;
  const cut = (index: number) => Math.min(bars.length - 1, Math.max(0, index));
  return {
    kind,
    from: { index: cut(a), price: from.price },
    to: { index: cut(b), price: to.price },
  };
}

const TICK = 0.05;
const STEPS_IN_VIEW = 50;

/** One press up or down: a fiftieth of the prices in view, in whole ticks. */
export function priceStep(bars: readonly Bar[]): number {
  const high = Math.max(...bars.map((bar) => bar.high));
  const low = Math.min(...bars.map((bar) => bar.low));
  const ticks = Math.round((high - low) / STEPS_IN_VIEW / TICK);
  return Number.isFinite(ticks) ? Math.max(1, ticks) * TICK : TICK;
}

export const roundPrice = (price: number): number => Math.round(price * 100) / 100;

/** Moves a point by whole bars and price steps. It stays on the bars there are and above zero. */
export function movePoint(
  point: Point,
  { bars: by, price }: { bars: number; price: number },
  bars: readonly Bar[],
  timeframe: Timeframe,
): Point {
  const last = bars.length - 1;
  const index = barIndexAt(point.time, bars, timeframe) + by;
  const bar = bars[Math.min(last, Math.max(0, index))];
  const moved = roundPrice(point.price + price);
  return { time: bar?.time ?? point.time, price: moved > 0 ? moved : point.price };
}
