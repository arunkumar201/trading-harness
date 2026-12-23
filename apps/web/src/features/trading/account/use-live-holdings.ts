import { useCallback, useSyncExternalStore } from "react";

import type { Position } from "@/api/types";
import { toNumber } from "@/lib/money";
import { useFeed } from "@/live/hooks";

/** What all holdings are worth at live prices. Re-renders only when the sum changes. */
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
      total += quantity * (quotes.get(symbol)?.last ?? toNumber(last_price));
    }
    return total;
  });
}
