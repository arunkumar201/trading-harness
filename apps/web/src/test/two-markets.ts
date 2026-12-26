import type { AccountBalance, AccountSnapshot, MarketNow, Position } from "@/api/types";
import { IST } from "@/lib/display";

import { makeAccount } from "./render";

/** A company that switched on US shares, on 26 November 2026 at 11:00 in India. */

export const US = "NYSE:HARBYLUX";

const market = (code: string, name: string, extra: Partial<MarketNow> = {}): MarketNow => ({
  code,
  name,
  country: "IN",
  currency: "INR",
  time_zone: IST,
  state: "open",
  holiday: null,
  closes_at: "2026-11-26T15:30:00+05:30",
  opens_at: "2026-11-27T09:15:00+05:30",
  sample: true,
  ...extra,
});
/** It is Thanksgiving there. */
const SHUT: Partial<MarketNow> = {
  country: "US",
  currency: "USD",
  time_zone: "America/New_York",
  state: "closed",
  holiday: "Thanksgiving Day",
  closes_at: null,
  opens_at: "2026-11-27T09:30:00-05:00",
};

export const INDIA_ALONE: MarketNow[] = [
  market("NSE", "National Stock Exchange of India"),
  market("BSE", "BSE (Bombay Stock Exchange)"),
];
export const TWO_MARKETS: MarketNow[] = [
  ...INDIA_ALONE,
  market("NYSE", "New York Stock Exchange", SHUT),
  market("NASDAQ", "Nasdaq Stock Market", SHUT),
];

const balance = (currency: string, equity: string, cash = equity): AccountBalance => ({
  currency,
  cash,
  equity,
  starting_cash: equity,
  realised_pnl: "0.00",
  unrealised_pnl: "0.00",
  charges_paid: "0.00",
});

export const US_POSITION: Position = {
  symbol: US,
  currency: "USD",
  quantity: 10,
  average_price: "50.00",
  last_price: "50.00",
  market_value: "500.00",
  unrealised_pnl: "0.00",
  sellable_quantity: 10,
};

/** ₹10,00,000, and $10,000 of which $500 is in shares. A dollar is ₹85. */
export function makeDollarAccount(extra: Partial<AccountSnapshot> = {}): AccountSnapshot {
  const rupees = balance("INR", "1000000.00");
  return makeAccount({
    balances: [rupees, balance("USD", "10000.00", "9500.00")],
    total: {
      currency: "INR",
      equity: "1850000.00",
      cash: "1807500.00",
      holdings: "42500.00",
      rates: [
        {
          currency: "USD",
          rate: "85.00",
          as_of: "2026-11-26T07:30:00Z",
          source: "sample",
          synthetic: true,
        },
      ],
    },
    positions: [US_POSITION],
    ...extra,
  });
}
