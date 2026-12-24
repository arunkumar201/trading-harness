/**
 * How the workspace names a stock. NSE and BSE listings of one company are separate instruments.
 * An NSE listing keeps its bare symbol ("RELIANCE"), as the backend's contract uses it. Any other
 * exchange is written in front ("BSE:RELIANCE"). The other services always write it in front
 * ("NSE:RELIANCE"), so pass their ids through `toKey` before matching them with anything here.
 * A market index is "INDEX:SAMPLE". It has a chart, and nobody can buy or sell it.
 */

export const EXCHANGES = ["NSE", "BSE"] as const;
export type Exchange = (typeof EXCHANGES)[number];

const DEFAULT_EXCHANGE: Exchange = "NSE";
const BSE_PREFIX = "BSE:";
const NSE_PREFIX = "NSE:";
const INDEX_PREFIX = "INDEX:";

/** "NSE:INFY" and "INFY" are both "INFY". "BSE:INFY" stays as it is. */
export function toKey(instrumentId: string): string {
  const id = instrumentId.trim().toUpperCase();
  return id.startsWith(NSE_PREFIX) ? id.slice(NSE_PREFIX.length) : id;
}

export function exchangeOf(key: string): Exchange {
  return key.startsWith(BSE_PREFIX) ? "BSE" : DEFAULT_EXCHANGE;
}

export const isIndex = (key: string): boolean => key.startsWith(INDEX_PREFIX);

/** What stands in front of or behind a ticker to tell it from others of the same name. */
export const MARKETS = [...EXCHANGES, "INDEX"] as const;
export const marketOf = (key: string): (typeof MARKETS)[number] =>
  isIndex(key) ? "INDEX" : exchangeOf(key);

/** Everything with a chart: the stocks, then the indices. */
export const withCharts = <T>(list: { instruments: T[]; indices?: T[] } | undefined): T[] => [
  ...(list?.instruments ?? []),
  ...(list?.indices ?? []),
];

/** The symbol as the exchange lists it, without the exchange in front. */
export function tickerOf(key: string): string {
  const id = toKey(key);
  const prefix = [BSE_PREFIX, INDEX_PREFIX].find((text) => id.startsWith(text)) ?? "";
  return id.slice(prefix.length);
}

/** A name in a sentence or on a button. Like the key, it says where from only when it isn't NSE. */
export function labelOf(key: string): string {
  return marketOf(key) === DEFAULT_EXCHANGE ? tickerOf(key) : `${tickerOf(key)} ${marketOf(key)}`;
}

/** From A to Z by ticker, with a company's NSE listing before its BSE one. */
export function compareKeys(a: string, b: string): number {
  return (
    tickerOf(a).localeCompare(tickerOf(b)) ||
    MARKETS.indexOf(marketOf(a)) - MARKETS.indexOf(marketOf(b))
  );
}

/** The "EXCHANGE:SYMBOL" form that the other services use. */
export function toInstrumentId(key: string): string {
  return `${marketOf(toKey(key))}:${tickerOf(key)}`;
}
