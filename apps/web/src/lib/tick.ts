/**
 * The smallest price step of a share: a cent in the US. For an Indian one it depends on the price band.
 *
 * NSE: the bands in force from 15 April 2025 (NSE circular CMTR67133, as set out in Zerodha's
 * bulletin). BSE: 1 paisa below ₹100 and 5 paise from there, from Geojit's help page. Neither was
 * checked against an exchange file, and BSE may have changed since. The exchange sets a stock's band
 * from the previous month's last close, so near a band edge this can differ. The backend decides.
 */
import { INDIAN_EXCHANGES, type Exchange, type IndianExchange } from "./instrument";

/** Highest price of each band, and its step, both in rupees. */
const BANDS: Record<IndianExchange, readonly (readonly [upTo: number, step: number])[]> = {
  NSE: [
    [249.99, 0.01],
    [1000, 0.05],
    [5000, 0.1],
    [10_000, 0.5],
    [20_000, 1],
    [Infinity, 5],
  ],
  BSE: [
    [99.99, 0.01],
    [Infinity, 0.05],
  ],
};

const DEFAULT_STEP = 0.05;
const CENT = 0.01;

/**
 * `reference` is a recent price of the stock. Without one the most common step is used. `least` is
 * the account's own smallest step in rupees, which can be larger than the exchange's.
 */
export function tickSize(
  reference: number | null | undefined,
  exchange: Exchange,
  least = 0,
): number {
  const indian = INDIAN_EXCHANGES.find((one) => one === exchange);
  if (!indian) return CENT;
  const known = reference && reference > 0;
  const band = known ? BANDS[indian].find(([upTo]) => reference <= upTo) : undefined;
  return Math.max(least, band?.[1] ?? DEFAULT_STEP);
}

export function isOnTick(price: number, step: number): boolean {
  const steps = price / step;
  return Math.abs(steps - Math.round(steps)) < 1e-6;
}

/** The nearest price on a step, never below one step. */
export function nearestPrice(price: number, step: number): number {
  return Number((Math.max(1, Math.round(price / step)) * step).toFixed(2));
}
