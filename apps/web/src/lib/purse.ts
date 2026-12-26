/**
 * An account can have rupees and dollars, and pays for a share only from the cash in its currency.
 * The two are never added up here: `total` has that from the backend, with the rate it used.
 */
import { useMemo } from "react";

import type { AccountBalance, AccountSnapshot, ExchangeRate, Money } from "@/api/types";
import { toNumber } from "@/lib/money";

/** Before the account is used for the first time in a new market. */
const NOTHING: Omit<AccountBalance, "currency"> = {
  cash: "0.00",
  equity: "0.00",
  starting_cash: "0.00",
  realised_pnl: "0.00",
  unrealised_pnl: "0.00",
  charges_paid: "0.00",
};

/**
 * What the account has in one currency, as an account of its own. `total` and the limits stay those
 * of the whole, in rupees.
 */
export function purseOf(account: AccountSnapshot, currency: string): AccountSnapshot {
  if (!account.total && currency === "INR") return account;
  const { currency: _, ...amounts } = account.balances.find((one) => one.currency === currency) ?? {
    currency,
    ...NOTHING,
  };
  return {
    ...account,
    ...amounts,
    positions: account.positions.filter((position) => position.currency === currency),
    orders: account.orders.filter((order) => order.currency === currency),
  };
}

export const usePurse = (account: AccountSnapshot, currency: string): AccountSnapshot =>
  useMemo(() => purseOf(account, currency), [account, currency]);

type Whole = Pick<AccountSnapshot, "total">;

export const rateOf = ({ total }: Whole, currency: string): ExchangeRate | undefined =>
  total?.rates.find((rate) => rate.currency === currency);

/** Rupees for one unit: 1 for a rupee, and null while there is no rate to go by. */
export const rupeesFor = (account: Whole, currency: string): number | null =>
  currency === "INR" ? 1 : toNumber(rateOf(account, currency)?.rate ?? null);

/** Everything the account has, in rupees. The limits go by it. */
export const wholeEquity = ({ total, equity }: Pick<AccountSnapshot, "total" | "equity">): Money =>
  total?.equity ?? equity;
