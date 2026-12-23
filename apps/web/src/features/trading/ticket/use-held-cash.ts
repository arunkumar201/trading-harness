import { useCallback, useSyncExternalStore } from "react";

import type { AccountSnapshot } from "@/api/types";
import { isWaiting } from "@/lib/order-words";
import { selectLast, useFeed, useWatchSymbols } from "@/live/hooks";

import { heldCash } from "./order-rules";

/** Cash that waiting buys will need. The ones at the market price follow the live price. */
export function useHeldCash(account: AccountSnapshot): number {
  const { quotes } = useFeed();
  const atMarket = account.orders
    .filter(({ side, status, price, trigger_price }) => {
      return side === "BUY" && isWaiting(status) && price === null && trigger_price === null;
    })
    .map(({ symbol }) => symbol);
  const key = [...new Set(atMarket)].sort().join(",");
  useWatchSymbols(key ? key.split(",") : []);
  const subscribe = useCallback(
    (listener: () => void) => {
      const stops = (key ? key.split(",") : []).map((symbol) => quotes.subscribe(symbol, listener));
      return () => stops.forEach((stop) => stop());
    },
    [quotes, key],
  );
  return useSyncExternalStore(subscribe, () =>
    heldCash(account, (symbol) => selectLast(quotes.get(symbol))),
  );
}
