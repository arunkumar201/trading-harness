import type { Bar, Quote, Timeframe } from "@/api/types";

import { barTimeAt, istDay } from "./time";

export interface LiveBar {
  bar: Bar;
  /** True when this bar comes after the last one, false when it replaces it. */
  isNew: boolean;
}

/**
 * Shares traded since the quote we saw before. A quote carries the total of its session, which
 * starts again at zero each day. With no earlier quote there is nothing to compare with, and the
 * bars that were loaded already count what came before, so the answer is zero.
 */
export function tradedSince(previous: Quote | null, quote: Quote): number {
  if (!previous) return 0;
  if (istDay(previous.time) !== istDay(quote.time)) return quote.volume;
  return Math.max(0, quote.volume - previous.volume);
}

/** What a quote does to the last bar. Null when the quote is older than that bar. */
export function applyQuote(
  last: Bar,
  previous: Quote | null,
  quote: Quote,
  timeframe: Timeframe,
): LiveBar | null {
  const time = barTimeAt(quote.time, last.time, timeframe);
  if (time < last.time) return null;
  const isNew = time > last.time;
  const price = quote.last;

  if (timeframe === "1d") {
    const from = isNew ? quote : last;
    return {
      isNew,
      bar: {
        time,
        open: from.open,
        high: Math.max(from.high, quote.high, price),
        low: Math.min(from.low, quote.low, price),
        close: price,
        volume: quote.volume,
      },
    };
  }

  const traded = tradedSince(previous, quote);
  if (isNew) {
    // A new week starts with this session, so all of the session counts, seen before or not.
    const volume = timeframe === "1w" ? quote.volume : traded;
    return { isNew, bar: { time, open: price, high: price, low: price, close: price, volume } };
  }
  return {
    isNew,
    bar: {
      ...last,
      high: Math.max(last.high, price),
      low: Math.min(last.low, price),
      close: price,
      volume: last.volume + traded,
    },
  };
}

/** Bars built from live prices that the backend does not have yet stay after a reload. */
export function keepNewerBars(loaded: readonly Bar[], shown: readonly Bar[]): Bar[] {
  const end = loaded.at(-1)?.time ?? -Infinity;
  return [...loaded, ...shown.filter((bar) => bar.time > end)];
}
