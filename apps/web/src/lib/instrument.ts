/**
 * How the workspace names a stock. NSE and BSE listings of one company are separate instruments.
 * An NSE listing keeps its bare symbol ("RELIANCE"), as the backend's contract uses it. Any other
 * exchange is written in front ("BSE:RELIANCE"). The other services always write it in front
 * ("NSE:RELIANCE"), so pass their ids through `toKey` before matching them with anything here.
 */

export const EXCHANGES = ["NSE", "BSE"] as const;
export type Exchange = (typeof EXCHANGES)[number];

const DEFAULT_EXCHANGE: Exchange = "NSE";
const BSE_PREFIX = "BSE:";
const NSE_PREFIX = "NSE:";

/** "NSE:INFY" and "INFY" are both "INFY". "BSE:INFY" stays as it is. */
export function toKey(instrumentId: string): string {
  const id = instrumentId.trim().toUpperCase();
  return id.startsWith(NSE_PREFIX) ? id.slice(NSE_PREFIX.length) : id;
}

export function exchangeOf(key: string): Exchange {
  return key.startsWith(BSE_PREFIX) ? "BSE" : DEFAULT_EXCHANGE;
}

/** The symbol as the exchange lists it, without the exchange in front. */
export function tickerOf(key: string): string {
  const id = toKey(key);
  return id.startsWith(BSE_PREFIX) ? id.slice(BSE_PREFIX.length) : id;
}

/** A stock's name in a sentence or on a button. Like the key, it says the exchange only for BSE. */
export function labelOf(key: string): string {
  return exchangeOf(key) === DEFAULT_EXCHANGE
    ? tickerOf(key)
    : `${tickerOf(key)} ${exchangeOf(key)}`;
}

/** From A to Z by ticker, with a company's NSE listing before its BSE one. */
export function compareKeys(a: string, b: string): number {
  return (
    tickerOf(a).localeCompare(tickerOf(b)) ||
    EXCHANGES.indexOf(exchangeOf(a)) - EXCHANGES.indexOf(exchangeOf(b))
  );
}

/** The "EXCHANGE:SYMBOL" form that the other services use. */
export function toInstrumentId(key: string): string {
  return `${exchangeOf(toKey(key))}:${tickerOf(key)}`;
}
