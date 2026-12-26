/**
 * How the workspace names a stock. NSE and BSE listings of one company are separate instruments.
 * An NSE listing keeps its bare symbol ("RELIANCE"), as the backend's contract uses it. Any other
 * exchange is written in front ("BSE:RELIANCE", "NYSE:HARBYLUX"). The other services always write it in front
 * ("NSE:RELIANCE"), so pass their ids through `toKey` before matching them with anything here.
 */

export const INDIAN_EXCHANGES = ["NSE", "BSE"] as const;
/** Only a company that switched on US shares has these two. */
export const EXCHANGES = [...INDIAN_EXCHANGES, "NYSE", "NASDAQ"] as const;
export type IndianExchange = (typeof INDIAN_EXCHANGES)[number];
export type Exchange = (typeof EXCHANGES)[number];

/** The countries whose shares there can be, by their ISO codes. */
export const COUNTRIES = ["IN", "US"] as const;
export type Country = (typeof COUNTRIES)[number];

const DEFAULT_EXCHANGE: Exchange = "NSE";
const NSE_PREFIX = "NSE:";

/** "NSE:INFY" and "INFY" are both "INFY". "BSE:INFY" stays as it is. */
export function toKey(instrumentId: string): string {
  const id = instrumentId.trim().toUpperCase();
  return id.startsWith(NSE_PREFIX) ? id.slice(NSE_PREFIX.length) : id;
}

export function exchangeOf(key: string): Exchange {
  const [first] = key.split(":", 1);
  return EXCHANGES.find((exchange) => exchange === first) ?? DEFAULT_EXCHANGE;
}

export const isIndian = (key: string): boolean =>
  INDIAN_EXCHANGES.some((exchange) => exchange === exchangeOf(key));

export const countryOf = (key: string): Country => (isIndian(key) ? "IN" : "US");

/** What a share is paid in. An order, a position and a draft say it themselves. */
export const currencyOf = (key: string): string => (isIndian(key) ? "INR" : "USD");

/** The symbol as the exchange lists it, without the exchange in front. */
export function tickerOf(key: string): string {
  const id = toKey(key);
  const prefix = `${exchangeOf(id)}:`;
  return id.startsWith(prefix) ? id.slice(prefix.length) : id;
}

/** A stock's name in a sentence or on a button. Like the key, it leaves out only NSE. */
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
