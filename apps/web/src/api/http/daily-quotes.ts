import { isIndian } from "@/lib/instrument";
import { ApiError, isAbort } from "../client";
import type { Bar, DataMeta, Quote, QuoteBatch } from "../types";
import { mapLimit, SYMBOL_CONCURRENCY } from "./async";
import { fetchDaily } from "./bars";
import { mergeMeta } from "./meta";
import type { Transport } from "./transport";

/** Long enough to hold two trading days across any run of holidays. */
const HISTORY_DAYS = 30;
/** 15:30 in India is 10:00 UTC, all year. For a share abroad only the day counts, which it keeps. */
const CLOSE_AFTER_MIDNIGHT_MS = 10 * 60 * 60 * 1000;
const FRESH_MS = 55_000;
/** Answers that mean a dash on the watchlist, and nothing wrong. */
const NO_PRICE = new Set(["no_prices", "no_prices_loaded"]);

interface Entry {
  quote: Quote | null;
  /** Null without a stored price. */
  meta: DataMeta | null;
  fetchedAt: number;
}

/** Null with fewer than two days: the previous close would have to be made up. */
export function quoteFromDaily(symbol: string, bars: readonly Bar[]): Quote | null {
  const last = bars.at(-1);
  const previous = bars.at(-2);
  if (!last || !previous) return null;
  return {
    symbol,
    last: last.close,
    open: last.open,
    high: last.high,
    low: last.low,
    prev_close: previous.close,
    volume: last.volume,
    time: last.time * 1000 + CLOSE_AFTER_MIDNIGHT_MS,
    is_close: true,
  };
}

/** Quotes made from daily closes, for a backend with no quotes of its own. */
export class DailyQuotes {
  private readonly transport: Transport;
  /** The feed subscribes afresh when a list scrolls. Without this each scroll would load every symbol. */
  private readonly entries = new Map<string, Entry>();
  /** Symbols the backend doesn't have. They stay on a saved watchlist, so don't ask each time. */
  private readonly unknown = new Map<string, ApiError>();

  constructor(transport: Transport) {
    this.transport = transport;
  }

  /** After a change of what the backend has. */
  forgetUnknown(): void {
    this.unknown.clear();
  }

  /** Leaves out symbols that fail. Rejects only when none could be read. */
  async load(symbols: readonly string[], signal: AbortSignal): Promise<QuoteBatch> {
    let failure: ApiError | null = null;
    const results = await mapLimit(
      symbols,
      SYMBOL_CONCURRENCY,
      async (symbol) => {
        try {
          return await this.entry(symbol, signal);
        } catch (error) {
          if (isAbort(error) || !(error instanceof ApiError)) throw error;
          if (error.code === "unauthorized") throw error;
          if (error.status === 404) this.unknown.set(symbol, error);
          failure ??= error;
          return null;
        }
      },
      signal,
    );
    const entries = results.filter((entry) => entry !== null);
    if (!entries.length && failure) throw failure;
    return {
      quotes: entries.flatMap(({ quote }) => (quote ? [quote] : [])),
      meta: mergeMeta(entries.flatMap(({ meta }) => (meta ? [meta] : []))),
    };
  }

  private async entry(symbol: string, signal: AbortSignal): Promise<Entry> {
    const missing = this.unknown.get(symbol);
    if (missing) throw missing;
    const known = this.entries.get(symbol);
    if (known && Date.now() - known.fetchedAt < FRESH_MS) return known;
    const entry: Entry = await fetchDaily(this.transport, symbol, HISTORY_DAYS, { signal }).then(
      ({ bars, meta }) => {
        const quote = quoteFromDaily(symbol, bars);
        if (quote && !meta.synthetic) quote.source = meta.source;
        if (quote && meta.synthetic && !isIndian(symbol)) quote.quality = "simulated";
        return { quote, meta, fetchedAt: Date.now() };
      },
      (error: unknown) => {
        // Asked again after a minute, as its prices may have been loaded by then.
        if (!(error instanceof ApiError && NO_PRICE.has(error.code))) throw error;
        return { quote: null, meta: null, fetchedAt: Date.now() };
      },
    );
    this.entries.set(symbol, entry);
    return entry;
  }
}
