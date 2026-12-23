import type { HarnessApi } from "../client";
import type { AccountSnapshot, Money, OrderTicket } from "../types";
import { createSampleApi, type SampleApiOptions } from "./index";

/** Tuesday 22 December 2026, 11:00:20 IST. */
export const TUESDAY = Date.UTC(2026, 11, 22, 5, 30, 20);

export interface TestClock {
  now: () => number;
  forward: (ms: number) => void;
}

export function testClock(start = TUESDAY): TestClock {
  let time = start;
  return {
    now: () => time,
    forward: (ms) => {
      time += ms;
    },
  };
}

export const testApi = (options: SampleApiOptions = {}): HarnessApi =>
  createSampleApi({ seed: 7, now: () => TUESDAY, storage: null, latencyMs: 0, ...options });

let orders = 0;

export const ticket = (changes: Partial<OrderTicket> = {}): OrderTicket => ({
  symbol: "RELIANCE",
  side: "BUY",
  quantity: 10,
  order_type: "MARKET",
  price: null,
  trigger_price: null,
  client_order_id: `test-${(orders += 1)}`,
  ...changes,
});

const paise = (rupees: Money) => Math.round(Number(rupees) * 100);

/** Cash plus the cost of what is held plus charges, less realised profit, in paise. */
export const booksTotal = (account: AccountSnapshot): number =>
  paise(account.cash) +
  account.positions.reduce(
    // Not from `average_price`, which is rounded to the paisa.
    (sum, position) => sum + paise(position.market_value) - paise(position.unrealised_pnl),
    0,
  ) +
  paise(account.charges_paid) -
  paise(account.realised_pnl);
