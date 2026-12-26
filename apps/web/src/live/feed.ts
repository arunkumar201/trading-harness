import { createStore, type StoreApi } from "zustand/vanilla";

import type { HarnessApi } from "@/api/client";
import type { BarCorrection, DataMeta, FeedState, Quote } from "@/api/types";

import { QuoteStore } from "./quote-store";

/** `stopped`: the connection is open, but the stream is quiet or the source has lost its prices. */
export type LiveState = FeedState | "stopped";

export interface FeedStatus {
  state: LiveState;
  detail: string | null;
  meta: DataMeta | null;
  /** The time as of the last second, in Unix ms, so that ages grow while no price comes. */
  now: number;
  /** How often prices came back after a break. What was built from prices may then have holes. */
  recoveries: number;
}

const RESUBSCRIBE_DELAY_MS = 50;
const CLOCK_MS = 1000;
/**
 * The backend writes at least every 2 seconds, also while no price changes. The clock looks once a
 * second, so silence is told within 5 seconds.
 */
const SILENT_MS = 4000;
/** Once prices stop, even a young one gets its age. */
const YOUNG_MS = 4000;
/** While other prices move, a thin stock may be quiet for a minute. The market service agrees. */
const QUIET_MS = 60_000;

const STOPPED = "New prices have stopped coming. The prices on screen may be old.";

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
    now: 0,
    recoveries: 0,
  }));

  private readonly api: HarnessApi;
  private readonly wanted = new Map<string, number>();
  private readonly correctionListeners = new Set<(correction: BarCorrection) => void>();
  private subscribed = "";
  private stop: (() => void) | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private clock: ReturnType<typeof setInterval> | null = null;
  /** When the stream last sent anything. One quiet stock says nothing of the stream. */
  private aliveAt = 0;
  /** When a price last changed, or the first ones came. */
  private movedAt = 0;
  /** What the backend adapter says, which knows of the connection and not of silence. */
  private reported: Pick<FeedStatus, "state" | "detail"> = { state: "connecting", detail: null };
  private broken = false;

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

  /** Each one-minute bar of a watched symbol that changed after it had closed. */
  subscribeCorrections(listener: (correction: BarCorrection) => void): () => void {
    this.correctionListeners.add(listener);
    return () => void this.correctionListeners.delete(listener);
  }

  close(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    this.stop?.();
    this.stop = null;
    this.subscribed = "";
    this.stopClock();
  }

  /** How old a price is in ms, once that is worth a mark. Null for a fresh one and for a day's close. */
  staleFor(symbol: string): number | null {
    const quote = this.quotes.get(symbol);
    if (!quote || quote.is_close) return null;
    const { state, meta, now } = this.status.getState();
    const sinceSeen = now - this.quotes.movedAt(symbol);
    // A made-up market may run on a clock of its own, so only a real price is held to its own time.
    const age = Math.max(0, sinceSeen, meta?.synthetic === false ? now - quote.time : 0);
    const running = state === "live" || state === "delayed";
    return quote.quality === "stale" || age >= (running ? QUIET_MS : YOUNG_MS) ? age : null;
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
    this.stop = symbols.length ? this.subscribe(symbols) : null;
    // After the new one has started, so prices don't pause while the list changes.
    previous?.();
    this.quotes.keepOnly(symbols);
    if (this.stop) this.clock ??= setInterval(this.tick, CLOCK_MS);
    else this.stopClock();
  }

  private subscribe(symbols: readonly string[]): () => void {
    let delivered = false;
    return this.api.streamQuotes(symbols, {
      onQuotes: ({ quotes, meta }) => {
        delivered = true;
        const status = this.status.getState();
        if (status.meta?.source !== meta.source || status.meta.synthetic !== meta.synthetic) {
          this.status.setState({ meta });
        }
        this.receive(quotes);
      },
      onCloses: (closes) => void this.quotes.push(closes),
      onCorrected: (correction) => {
        for (const listener of this.correctionListeners) listener(correction);
      },
      onAlive: () => {
        this.aliveAt = Date.now();
        this.showState();
      },
      onState: (state, detail) => {
        // A new subscription starts with "connecting" too, but that is not a break.
        if (delivered && (state === "connecting" || state === "offline")) this.broken = true;
        this.reported = { state, detail: detail ?? null };
        this.showState();
      },
    });
  }

  private receive(quotes: readonly Quote[]): void {
    const moved = this.quotes.push(quotes);
    const now = Date.now();
    if (moved && this.movedAt && now - this.movedAt >= QUIET_MS) this.broken = true;
    if (moved || !this.movedAt) this.movedAt = now;
    this.aliveAt = now;
    this.showState();
    if (!this.broken) return;
    this.broken = false;
    this.status.setState(({ recoveries }) => ({ recoveries: recoveries + 1 }));
  }

  private readonly tick = (): void => {
    this.status.setState({ now: Date.now() });
    this.showState();
  };

  private showState(): void {
    const silent = this.aliveAt > 0 && Date.now() - this.aliveAt >= SILENT_MS;
    const { state, detail } =
      this.reported.state === "live" && (silent || this.isAllStale())
        ? { state: "stopped" as const, detail: STOPPED }
        : this.reported;
    const shown = this.status.getState();
    if (shown.state !== state || shown.detail !== detail) this.status.setState({ state, detail });
  }

  /** The source marks each price that is too old for its stock. One may just be a quiet stock. */
  private isAllStale(): boolean {
    const quotes = [...this.wanted.keys()]
      .flatMap((symbol) => this.quotes.get(symbol) ?? [])
      // A day's close is no sign that prices still move.
      .filter(({ is_close }) => !is_close);
    return quotes.length > 1 && quotes.every(({ quality }) => quality === "stale");
  }

  private stopClock(): void {
    if (this.clock) clearInterval(this.clock);
    this.clock = null;
    this.movedAt = 0;
    this.aliveAt = 0;
  }
}
