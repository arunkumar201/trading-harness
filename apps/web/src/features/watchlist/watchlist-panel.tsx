import { useCallback, useMemo } from "react";

import { useAccountIsSample, useInstruments } from "@/api/queries";
import { EmptyState } from "@/components/panel-states";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { useWatchSymbols } from "@/live/hooks";
import { usePreferences, watchedIn } from "@/workspace/preferences";
import { useUnpriced } from "@/workspace/use-unpriced";
import { useWatchlistUnsaved } from "@/workspace/use-watchlist-sync";

import { AddSymbol } from "./add-symbol";
import { ListPicker } from "./list-picker";
import { useRowControls } from "./use-row-controls";
import { WatchlistRow } from "./watchlist-row";

export function WatchlistPanel() {
  const watchlist = usePreferences(watchedIn);
  const selected = usePreferences((state) => state.symbol);
  const setSymbol = usePreferences((state) => state.setSymbol);
  const addToWatchlist = usePreferences((state) => state.addToWatchlist);
  const unsaved = useWatchlistUnsaved();
  const saidAbove = useAccountIsSample();
  const { data } = useInstruments();
  // A share without a price has its name in the list of every share only.
  const { found } = useUnpriced(data?.instruments, watchlist);
  const names = useMemo(
    () =>
      new Map(
        [...(found?.listings ?? []), ...(data?.instruments ?? [])].map(({ symbol, name }) => [
          symbol,
          name,
        ]),
      ),
    [data, found],
  );
  const rows = useRowControls(watchlist);
  useWatchSymbols(watchlist);

  const pick = useCallback(
    (symbol: string) => {
      if (watchedIn(usePreferences.getState()).includes(symbol)) setSymbol(symbol);
      else addToWatchlist(symbol);
    },
    [addToWatchlist, setSymbol],
  );

  const tabbable =
    [rows.focused, selected].find((symbol) => symbol !== null && watchlist.includes(symbol)) ??
    watchlist[0];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="relative flex shrink-0 border-b">
        <ListPicker />
        <AddSymbol watchlist={watchlist} inputRef={rows.addRef} onPick={pick} />
      </div>
      {!saidAbove && <SamplePricesBadge className="mx-3 my-0.5 self-start" />}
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
      {unsaved && (
        <p role="alert" className="shrink-0 border-t px-3 py-1 text-xs text-muted-foreground">
          Not saved to your account yet. This browser keeps your list and tries again.
        </p>
      )}
      <span role="status" className="sr-only">
        {rows.announcement}
      </span>
    </div>
  );
}
