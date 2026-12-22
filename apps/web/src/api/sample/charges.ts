import type { Exchange } from "@/lib/instrument";
import type { Side } from "../types";

/** Charges on delivery trades (CNC), as fractions of the value traded. Brokerage is zero. */
export const DELIVERY_RATES = {
  /** Securities transaction tax, on both sides. */
  stt: 0.001,
  sebi: 0.000001,
  /** On buys only. */
  stampDuty: 0.00015,
  /** On the exchange and SEBI fees. */
  gst: 0.18,
} as const;

export interface Charges {
  stt: number;
  exchange: number;
  sebi: number;
  gst: number;
  stamp_duty: number;
}

/**
 * What the exchange takes on each side. The prediction package read these from Zerodha's charges page
 * on 2026-12-22, with BSE's lower fee from 2027.
 */
function exchangeRate(exchange: Exchange, date: string): number {
  if (exchange === "NSE") return 0.0000307;
  return date < "2027-01-01" ? 0.0000375 : 0.00003;
}

export interface TradeValue {
  side: Side;
  value: number;
  exchange: Exchange;
  /** The day of the trade, as YYYY-MM-DD. */
  date: string;
}

/** Not rounded, in the unit `value` is in. */
export function deliveryCharges({ side, value, exchange: where, date }: TradeValue): Charges {
  const exchange = value * exchangeRate(where, date);
  const sebi = value * DELIVERY_RATES.sebi;
  return {
    stt: value * DELIVERY_RATES.stt,
    exchange,
    sebi,
    gst: (exchange + sebi) * DELIVERY_RATES.gst,
    stamp_duty: side === "BUY" ? value * DELIVERY_RATES.stampDuty : 0,
  };
}

/** What a trade costs, each charge rounded to whole paise as a contract note shows it. */
export function chargesInPaise(trade: TradeValue): number {
  return Object.values(deliveryCharges(trade)).reduce((sum, charge) => sum + Math.round(charge), 0);
}
