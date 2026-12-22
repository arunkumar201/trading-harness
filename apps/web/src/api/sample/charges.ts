import type { Side } from "../types";

/** Charges on delivery trades (CNC) on NSE, as fractions of the value traded. Brokerage is zero. */
export const DELIVERY_RATES = {
  /** Securities transaction tax, on both sides. */
  stt: 0.001,
  exchange: 0.0000297,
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

/** Not rounded, in the unit `value` is in. */
export function deliveryCharges(side: Side, value: number): Charges {
  const exchange = value * DELIVERY_RATES.exchange;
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
export function chargesInPaise(side: Side, value: number): number {
  return Object.values(deliveryCharges(side, value)).reduce(
    (sum, charge) => sum + Math.round(charge),
    0,
  );
}
