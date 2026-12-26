import type { Bar, OrderView } from "@/api/types";

/** Data for the tests in this folder. */
export function makeBar(time: number, close: number, extra: Partial<Bar> = {}): Bar {
  return { time, open: close, high: close + 1, low: close - 1, close, volume: 100, ...extra };
}

export function makeOrder(extra: Partial<OrderView> = {}): OrderView {
  return {
    id: "order-1",
    symbol: "TCS",
    currency: "INR",
    side: "BUY",
    quantity: 10,
    filled_quantity: 10,
    order_type: "MARKET",
    price: null,
    trigger_price: null,
    status: "COMPLETE",
    average_price: "100.00",
    charges: "0.00",
    reason: null,
    placed_at: "2026-12-22T10:00:00+05:30",
    filled_at: null,
    ...extra,
  };
}

/** Unix seconds of a moment in India, such as "2026-12-22T09:15". */
export const ist = (moment: string): number => Date.parse(`${moment}:00+05:30`) / 1000;

/** Midnight UTC of a day, as daily bars carry it. */
export const day = (date: string): number => Date.parse(`${date}T00:00:00Z`) / 1000;
