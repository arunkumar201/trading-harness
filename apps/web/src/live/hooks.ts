import { createContext, use, useCallback, useEffect, useSyncExternalStore } from "react";
import { useStore } from "zustand";

import type { Quote } from "@/api/types";

import type { FeedStatus, LiveFeed } from "./feed";

export const FeedContext = createContext<LiveFeed | null>(null);

export function useFeed(): LiveFeed {
  const feed = use(FeedContext);
  if (!feed) throw new Error("useFeed needs a FeedContext above it");
  return feed;
}

export function useFeedStatus<T>(select: (status: FeedStatus) => T): T {
  return useStore(useFeed().status, select);
}

/** Keeps these symbols on the live stream while the component is mounted. */
export function useWatchSymbols(symbols: readonly string[]): void {
  const feed = useFeed();
  const key = symbols.join(",");
  useEffect(() => feed.watch(key ? key.split(",") : []), [feed, key]);
}

/**
 * Part of the latest quote. Re-renders only when what `select` returns changes, so return a number
 * or a string, never a new object. Pass a `select` defined outside the component.
 */
export function useQuoteValue<T extends string | number | null>(
  symbol: string,
  select: (quote: Quote | undefined) => T,
): T {
  const { quotes } = useFeed();
  const subscribe = useCallback(
    (listener: () => void) => quotes.subscribe(symbol, listener),
    [quotes, symbol],
  );
  return useSyncExternalStore(subscribe, () => select(quotes.get(symbol)));
}

export const selectLast = (quote: Quote | undefined): number | null => quote?.last ?? null;

export const selectChange = (quote: Quote | undefined): number | null =>
  quote ? quote.last - quote.prev_close : null;

export const selectChangePct = (quote: Quote | undefined): number | null =>
  quote?.prev_close ? ((quote.last - quote.prev_close) / quote.prev_close) * 100 : null;

export const selectVolume = (quote: Quote | undefined): number | null => quote?.volume ?? null;
