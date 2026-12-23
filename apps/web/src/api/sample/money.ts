/** Prices and money are whole paise inside the sample backend. Rupees exist only at its edge. */
import type { Money, Side } from "../types";

/** The smallest price step on NSE: 5 paise. */
export const TICK = 5;

const SLIPPAGE_BPS = 5;
const BPS = 10_000;

export const toRupees = (paise: number): number => paise / 100;
/** Rupees as the API sends them: text, to the paisa. */
export const toMoney = (paise: number): Money => toRupees(Math.round(paise)).toFixed(2);
export const toPaise = (rupees: number): number => Math.round(rupees * 100);

export const nearestTick = (paise: number): number =>
  Math.max(TICK, Math.round(paise / TICK) * TICK);

/** What a market order pays or gets: a little worse than the last price, rounded against the trader. */
export function withSlippage(last: number, side: Side): number {
  const step = BPS * TICK;
  return side === "BUY"
    ? Math.ceil((last * (BPS + SLIPPAGE_BPS)) / step) * TICK
    : Math.max(TICK, Math.floor((last * (BPS - SLIPPAGE_BPS)) / step) * TICK);
}

/** Reads a typed array and fails loudly instead of handing back undefined. */
export function at(values: ArrayLike<number>, index: number): number {
  const value = values[index];
  if (value === undefined) throw new RangeError(`No value at ${index}`);
  return value;
}
