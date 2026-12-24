import { ApiError } from "../../client";
import type { Bar, IndexLevel, Instrument, Quote, Timeframe } from "../../types";
import { barsFor } from "./bars";
import type { SampleMarket } from "./market";
import { isoDate } from "./session";
import { changePct } from "./views";

/** Made up, and named so: its level must never pass for that of a real index. */
export const SAMPLE_INDEX: Instrument = {
  symbol: "INDEX:SAMPLE",
  name: "Sample Market Index",
  sector: "",
  exchange: "INDEX",
  isin: null,
};

const PRICES = ["open", "high", "low", "close"] as const;

const average = <T>(items: readonly T[], read: (item: T) => number): number =>
  Math.round((items.reduce((sum, item) => sum + read(item), 0) / items.length) * 100) / 100;

/** The average price of the sample companies, as the backend makes its sample index. */
export function indexBars(market: SampleMarket, timeframe: Timeframe): Bar[] {
  if (timeframe !== "1d" && timeframe !== "1w") {
    throw new ApiError(
      "unsupported_timeframe",
      "An index has one level a day here. Choose 1d or 1w.",
      404,
    );
  }
  const all = market.companies.map(({ symbol }) => barsFor(market, symbol, timeframe));
  return (all[0] ?? []).map(({ time }, i) => {
    const day = all.flatMap((bars) => bars[i] ?? []);
    const [open = 0, high = 0, low = 0, close = 0] = PRICES.map((name) =>
      average(day, (bar) => bar[name]),
    );
    return { time, open, high, low, close, volume: 0 };
  });
}

export function indexQuote(market: SampleMarket): Quote {
  const quotes = market.companies.map(({ symbol }) => market.quote(symbol));
  return {
    symbol: SAMPLE_INDEX.symbol,
    last: average(quotes, (quote) => quote.last),
    open: average(quotes, (quote) => quote.open),
    high: average(quotes, (quote) => quote.high),
    low: average(quotes, (quote) => quote.low),
    prev_close: average(quotes, (quote) => quote.prev_close),
    volume: 0,
    time: Math.max(...quotes.map(({ time }) => time)),
  };
}

export function indexLevel(market: SampleMarket): IndexLevel {
  const { last, prev_close } = indexQuote(market);
  return {
    symbol: SAMPLE_INDEX.symbol,
    name: SAMPLE_INDEX.name,
    date: isoDate(market.session),
    level: last,
    change: last - prev_close,
    change_pct: changePct(last, prev_close),
    source: "Average price of the sample stocks",
    synthetic: true,
  };
}
