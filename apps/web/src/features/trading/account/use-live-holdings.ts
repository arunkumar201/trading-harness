import { useCallback, useSyncExternalStore } from "react";

import type { Position } from "@/api/types";
import { useFeed } from "@/live/hooks";

import { toPaise } from "./paise";

/** What all holdings are worth at live prices, in paise. Re-renders only when the sum changes. */
export function useLiveHoldings(positions: readonly Position[]): number {
  const { quotes } = useFeed();
  const subscribe = useCallback(
    (listener: () => void) => {
      const stops = positions.map(({ symbol }) => quotes.subscribe(symbol, listener));
      return () => {
        for (const stop of stops) stop();
      };
    },
    [quotes, positions],
  );
  return useSyncExternalStore(subscribe, () => {
    let total = 0;
    for (const { symbol, quantity, last_price } of positions) {
      total += quantity * toPaise(quotes.get(symbol)?.last ?? last_price);
    }
    return total;
  });
}

/** What was paid, from the account's own figures. `average_price` is rounded and would drift. */
export const costOf = ({ market_value, unrealised_pnl }: Position): number =>
  toPaise(market_value) - toPaise(unrealised_pnl);
