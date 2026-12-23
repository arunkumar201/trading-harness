import type { Quote } from "@/api/types";

type Listener = () => void;
type RawListener = (quote: Quote) => void;

const isMove = (before: Quote, after: Quote): boolean =>
  after.time !== before.time || after.last !== before.last || after.volume !== before.volume;

/**
 * Live prices, kept outside React. A tick wakes only the components that show that symbol, and
 * ticks that arrive within one frame are drawn once. Putting quotes in React state or context
 * would re-render the whole workspace on every tick.
 */
export class QuoteStore {
  private readonly quotes = new Map<string, Quote>();
  private readonly moved = new Map<string, number>();
  private readonly dirty = new Set<string>();
  private readonly listeners = new Map<string, Set<Listener>>();
  private readonly rawListeners = new Set<RawListener>();
  private scheduled = false;
  private readonly requestFrame: (run: () => void) => unknown;

  constructor(requestFrame: (run: () => void) => unknown = (run) => requestAnimationFrame(run)) {
    this.requestFrame = requestFrame;
  }

  get = (symbol: string): Quote | undefined => this.quotes.get(symbol);

  /** When this page last saw the price or its volume change, in Unix ms. 0 for an unknown symbol. */
  movedAt = (symbol: string): number => this.moved.get(symbol) ?? 0;

  /** True when a price that was known changed. A price sent again unchanged is no sign of life. */
  push(quotes: readonly Quote[]): boolean {
    let moved = false;
    for (const quote of quotes) {
      const current = this.quotes.get(quote.symbol);
      // Late or repeated messages must not move a price backwards in time.
      if (current && quote.time < current.time) continue;
      this.quotes.set(quote.symbol, quote);
      if (!current || isMove(current, quote)) {
        this.moved.set(quote.symbol, Date.now());
        moved ||= current !== undefined;
      }
      this.dirty.add(quote.symbol);
      for (const listener of this.rawListeners) listener(quote);
    }
    if (this.dirty.size && !this.scheduled) {
      this.scheduled = true;
      this.requestFrame(this.flush);
    }
    return moved;
  }

  /** Drops the prices of all other symbols. Nothing updates them, so later they would look like new. */
  keepOnly(symbols: readonly string[]): void {
    const kept = new Set(symbols);
    for (const symbol of this.quotes.keys()) {
      if (kept.has(symbol)) continue;
      this.quotes.delete(symbol);
      this.moved.delete(symbol);
    }
  }

  /** Called at most once a frame while `symbol` changes. */
  subscribe = (symbol: string, listener: Listener): (() => void) => {
    let set = this.listeners.get(symbol);
    if (!set) {
      set = new Set();
      this.listeners.set(symbol, set);
    }
    set.add(listener);
    return () => {
      set.delete(listener);
      if (!set.size && this.listeners.get(symbol) === set) this.listeners.delete(symbol);
    };
  };

  /** Every quote as it arrives, also in a hidden tab, where browsers stop drawing frames. For alerts. */
  subscribeRaw = (listener: RawListener): (() => void) => {
    this.rawListeners.add(listener);
    return () => this.rawListeners.delete(listener);
  };

  private readonly flush = (): void => {
    this.scheduled = false;
    const changed = [...this.dirty];
    this.dirty.clear();
    const woken = new Set<Listener>();
    for (const symbol of changed) {
      for (const listener of this.listeners.get(symbol) ?? []) woken.add(listener);
    }
    for (const listener of woken) listener();
  };
}
