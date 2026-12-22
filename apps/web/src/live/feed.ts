import { createStore, type StoreApi } from "zustand/vanilla";

import type { HarnessApi } from "@/api/client";
import type { DataMeta, FeedState } from "@/api/types";

import { QuoteStore } from "./quote-store";

export interface FeedStatus {
  state: FeedState;
  detail: string | null;
  meta: DataMeta | null;
}

const RESUBSCRIBE_DELAY_MS = 50;

/**
 * One price stream for the whole workspace. Panels say which symbols they show with `watch`, and
 * the feed keeps a single subscription to all of them.
 */
export class LiveFeed {
  readonly quotes: QuoteStore;
  readonly status: StoreApi<FeedStatus> = createStore<FeedStatus>(() => ({
    state: "connecting",
    detail: null,
    meta: null,
  }));

  private readonly api: HarnessApi;
  private readonly wanted = new Map<string, number>();
  private subscribed = "";
  private stop: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(api: HarnessApi, quotes = new QuoteStore()) {
    this.api = api;
    this.quotes = quotes;
  }

  watch(symbols: readonly string[]): () => void {
    for (const symbol of symbols) this.wanted.set(symbol, (this.wanted.get(symbol) ?? 0) + 1);
    this.schedule();
    let active = true;
    return () => {
      if (!active) return;
      active = false;
      for (const symbol of symbols) {
        const count = (this.wanted.get(symbol) ?? 0) - 1;
        if (count > 0) this.wanted.set(symbol, count);
        else this.wanted.delete(symbol);
      }
      this.schedule();
    };
  }

  close(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.stop?.();
    this.stop = null;
    this.subscribed = "";
  }

  /** Panels mount and scroll in bursts, so changes are gathered into one new subscription. */
  private schedule(): void {
    if (this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = null;
      this.connect();
    }, RESUBSCRIBE_DELAY_MS);
  }

  private connect(): void {
    const symbols = [...this.wanted.keys()].sort();
    const key = symbols.join(",");
    if (key === this.subscribed) return;
    this.subscribed = key;
    const previous = this.stop;
    this.stop = symbols.length
      ? this.api.streamQuotes(symbols, {
          onQuotes: ({ quotes, meta }) => {
            const status = this.status.getState();
            if (status.meta?.source !== meta.source || status.meta.synthetic !== meta.synthetic) {
              this.status.setState({ meta });
            }
            this.quotes.push(quotes);
          },
          onState: (state, detail) => this.status.setState({ state, detail: detail ?? null }),
        })
      : null;
    // After the new one has started, so prices don't pause while the list changes.
    previous?.();
    this.quotes.keepOnly(symbols);
  }
}
