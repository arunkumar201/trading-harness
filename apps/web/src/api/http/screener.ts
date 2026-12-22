import { rsi, sma } from "@/lib/indicators";

import { ApiError, type CallOptions, isAbort } from "../client";
import type { Bar, DataMeta, Instrument, ScreenerData, ScreenerRow } from "../types";
import { mapLimit, SYMBOL_CONCURRENCY } from "./async";
import { fetchDaily } from "./bars";
import { instrumentList, screenerData } from "./market-shapes";
import { mergeMeta } from "./meta";
import type { Transport } from "./transport";

const MAX_SYMBOLS = 250;
const HISTORY_DAYS = 400;
const YEAR_SECONDS = 365 * 86_400;
const NAMES_SHOWN = 5;

/** Null when there are too few days to say how the price changed. */
export function screenerRow(instrument: Instrument, bars: readonly Bar[]): ScreenerRow | null {
  const last = bars.at(-1);
  const previous = bars.at(-2);
  if (!last || !previous?.close) return null;
  const closes = bars.map((bar) => bar.close);
  const year = bars.filter((bar) => bar.time > last.time - YEAR_SECONDS);
  return {
    symbol: instrument.symbol,
    name: instrument.name,
    sector: instrument.sector,
    last: last.close,
    change_pct: ((last.close - previous.close) / previous.close) * 100,
    volume: last.volume,
    rsi_14: rsi(closes, 14).at(-1) ?? null,
    sma_50: sma(closes, 50).at(-1) ?? null,
    high_52w: Math.max(...year.map((bar) => bar.high)),
    low_52w: Math.min(...year.map((bar) => bar.low)),
  };
}

export async function fetchScreener(
  transport: Transport,
  { signal }: CallOptions = {},
): Promise<ScreenerData> {
  const ready = await transport.optional("screener", () =>
    transport.json("/api/v1/market/screener", screenerData, { signal }),
  );
  return ready ?? buildScreener(transport, signal);
}

async function buildScreener(transport: Transport, signal?: AbortSignal): Promise<ScreenerData> {
  const { instruments, meta } = await transport.json("/api/v1/market/instruments", instrumentList, {
    signal,
  });
  const chosen = instruments.slice(0, MAX_SYMBOLS);
  const rows: ScreenerRow[] = [];
  const metas: DataMeta[] = [];
  const left: string[] = [];
  let failure: ApiError | null = null;

  const results = await mapLimit(
    chosen,
    SYMBOL_CONCURRENCY,
    async (instrument) => {
      try {
        const daily = await fetchDaily(transport, instrument.symbol, HISTORY_DAYS, { signal });
        return { row: screenerRow(instrument, daily.bars), meta: daily.meta };
      } catch (error) {
        // Without a sign-in every other symbol fails too.
        const fatal = isAbort(error) || !(error instanceof ApiError);
        if (fatal || error.code === "unauthorized") throw error;
        failure ??= error;
        return null;
      }
    },
    signal,
  );
  results.forEach((result, i) => {
    if (result) metas.push(result.meta);
    if (result?.row) rows.push(result.row);
    else left.push(chosen[i]?.symbol ?? "");
  });
  if (!metas.length && failure) throw failure;

  const merged = mergeMeta(metas.length ? metas : [meta]);
  const issues = [...merged.issues];
  if (left.length) issues.push(leftOut(left));
  if (instruments.length > chosen.length) {
    issues.push(`Only the first ${MAX_SYMBOLS} of ${instruments.length} symbols are shown.`);
  }
  return { rows, meta: { ...merged, issues } };
}

function leftOut(symbols: string[]): string {
  const names = symbols.slice(0, NAMES_SHOWN).join(", ");
  const more = symbols.length - NAMES_SHOWN;
  return `No usable price history for ${names}${more > 0 ? ` and ${more} more` : ""}.`;
}
