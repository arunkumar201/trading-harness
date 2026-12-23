import { useCallback, useMemo } from "react";

import { useCan, useInstruments } from "@/api/queries";
import { EmptyState } from "@/components/panel-states";
import { useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { AddSymbol } from "./add-symbol";
import { MarketLine } from "./market-line";
import { useRowControls } from "./use-row-controls";
import { WatchlistRow } from "./watchlist-row";

export function WatchlistPanel() {
  const watchlist = usePreferences((state) => state.watchlist);
  const selected = usePreferences((state) => state.symbol);
  const setSymbol = usePreferences((state) => state.setSymbol);
  const addToWatchlist = usePreferences((state) => state.addToWatchlist);
  const { data } = useInstruments();
  const names = useMemo(
    () => new Map(data?.instruments.map(({ symbol, name }) => [symbol, name])),
    [data],
  );
  const canTrade = useCan("trader");
  const rows = useRowControls(watchlist, canTrade);
  useWatchSymbols(watchlist);

  const pick = useCallback(
    (symbol: string) => {
      if (usePreferences.getState().watchlist.includes(symbol)) setSymbol(symbol);
      else addToWatchlist(symbol);
    },
    [addToWatchlist, setSymbol],
  );

  const tabbable =
    [rows.focused, selected].find((symbol) => symbol !== null && watchlist.includes(symbol)) ??
    watchlist[0];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <MarketLine />
      <AddSymbol watchlist={watchlist} inputRef={rows.addRef} onPick={pick} />
      {watchlist.length ? (
        <ul
          ref={rows.listRef}
          aria-label="Watchlist"
          className="min-h-0 flex-1 overflow-y-auto overscroll-contain"
        >
          {watchlist.map((symbol) => (
            <WatchlistRow
              key={symbol}
              symbol={symbol}
              name={names.get(symbol) ?? ""}
              selected={symbol === selected}
              tabbable={symbol === tabbable}
              canTrade={canTrade}
              onSelect={setSymbol}
              onFocus={rows.onFocus}
              onKeyDown={rows.onKeyDown}
              onAction={rows.onAction}
            />
          ))}
        </ul>
      ) : (
        <div className="min-h-0 flex-1">
          <EmptyState title="Your watchlist is empty">
            Search above to add a symbol, or add one from the screener.
          </EmptyState>
        </div>
      )}
      <span role="status" className="sr-only">
        {rows.announcement}
      </span>
    </div>
  );
}
