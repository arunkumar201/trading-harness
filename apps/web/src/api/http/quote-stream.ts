import { ApiError, type QuoteStreamHandlers } from "../client";
import type { FeedState, QuoteBatch } from "../types";
import { sleep } from "./async";
import { barCorrection } from "./bars";
import type { DailyQuotes } from "./daily-quotes";
import { record } from "./decode";
import { decoded, parseJson } from "./errors";
import { quoteBatch } from "./market-shapes";
import { readSse } from "./sse";
import type { Transport } from "./transport";

const FIRST_RETRY_MS = 1000;
const LONGEST_RETRY_MS = 30_000;
const QUOTES_EVERY_MS = 5000;
const DAILY_EVERY_MS = 60_000;
/** A dead connection can look open for a long time, and old prices must not pass for live ones. */
const SILENCE_LIMIT_MS = 60_000;
/** The backend refuses a stream of more, and a full watchlist with an open chart has more. */
const STREAM_SYMBOLS = 500;

const LOST = "Lost the live price stream. Trying again.";
const MISSED = "Some live prices were missed. Catching up.";
const POLLED = "Prices refresh every 5 seconds. There are no live prices yet.";
const LAST_CLOSE = "Prices are the last daily close. There are no live prices yet.";

/** Doubles each time. Half of it is random, so many tabs don't come back at the same moment. */
export function retryDelay(failures: number, random = Math.random): number {
  const ceiling = Math.min(LONGEST_RETRY_MS, FIRST_RETRY_MS * 2 ** (failures - 1));
  return ceiling / 2 + (ceiling / 2) * random();
}

const query = (symbols: readonly string[]) =>
  `?symbols=${symbols.map(encodeURIComponent).join(",")}`;

/**
 * Prices for some symbols from the best source this backend has: its stream, then its quotes
 * endpoint, then daily closes. After `stop` no handler is called again.
 */
export class QuoteSubscription {
  private readonly transport: Transport;
  private readonly daily: DailyQuotes;
  private readonly symbols: readonly string[];
  private readonly handlers: QuoteStreamHandlers;
  private readonly closing = new AbortController();
  private failures = 0;
  private told = "";

  constructor(
    transport: Transport,
    daily: DailyQuotes,
    symbols: readonly string[],
    handlers: QuoteStreamHandlers,
  ) {
    this.transport = transport;
    this.daily = daily;
    this.symbols = symbols;
    this.handlers = handlers;
  }

  async start(): Promise<void> {
    const { signal } = this.closing;
    this.tell("connecting");
    while (!signal.aborted) {
      const wait = await this.attempt();
      await sleep(wait, signal);
      if (this.failures) this.tell("connecting");
    }
  }

  stop = (): void => this.closing.abort();

  /** One try. Returns how long to wait before the next. */
  private async attempt(): Promise<number> {
    const { signal } = this.closing;
    const { transport } = this;
    try {
      const streamed = await transport.optional("quote stream", () => this.readStream());
      if (streamed) return 0;
      const batch = await transport.optional("quotes", () =>
        transport.json(`/api/v1/market/quotes${query(this.symbols)}`, quoteBatch, { signal }),
      );
      if (batch) {
        this.deliver(batch, "delayed", POLLED);
        return QUOTES_EVERY_MS;
      }
      this.deliver(await this.daily.load(this.symbols, signal), "delayed", LAST_CLOSE);
      return DAILY_EVERY_MS;
    } catch (error) {
      if (signal.aborted) return 0;
      this.failures += 1;
      this.tell("offline", error instanceof ApiError ? error.message : LOST);
      return retryDelay(this.failures);
    }
  }

  /**
   * One stream, or several for a long list, which end together. Resolves true after a long silence, to
   * connect again at once. Any other end rejects.
   */
  private async readStream(): Promise<true> {
    const connection = new AbortController();
    const close = () => connection.abort();
    const { signal } = this.closing;
    signal.addEventListener("abort", close, { once: true });
    const parts: Promise<never>[] = [];
    // Live only once every part has prices. Else a part that always fails would be tried again each second.
    const early: QuoteBatch[] = [];
    let silent = Math.ceil(this.symbols.length / STREAM_SYMBOLS);
    const onQuotes = (batch: QuoteBatch, first: boolean) => {
      if (first) silent -= 1;
      early.push(batch);
      if (silent) return;
      for (const ready of early.splice(0)) this.deliver(ready, "live");
    };
    try {
      for (let at = 0; at < this.symbols.length; at += STREAM_SYMBOLS) {
        const symbols = this.symbols.slice(at, at + STREAM_SYMBOLS);
        parts.push(this.readPart(symbols, connection, onQuotes));
      }
      return await Promise.race(parts);
    } catch (error) {
      if (!connection.signal.aborted || signal.aborted) throw error;
      this.tell("connecting");
      return true;
    } finally {
      close();
      signal.removeEventListener("abort", close);
    }
  }

  /** Never resolves. Aborts `connection`, and with it the other parts, after a long silence. */
  private async readPart(
    symbols: readonly string[],
    connection: AbortController,
    onQuotes: (batch: QuoteBatch, first: boolean) => void,
  ): Promise<never> {
    const { signal } = connection;
    const close = () => connection.abort();
    let silence = setTimeout(close, SILENCE_LIMIT_MS);
    // shortcut: one stream of several that alone goes quiet is hidden by the others' signs of life
    // until SILENCE_LIMIT_MS. Report each part's silence if that ever happens.
    const onBytes = () => {
      this.handlers.onAlive?.();
      clearTimeout(silence);
      silence = setTimeout(close, SILENCE_LIMIT_MS);
    };
    let first = true;
    let seen = 0;
    try {
      const path = `/api/v1/market/stream${query(symbols)}`;
      const body = await this.transport.stream(path, { signal });
      for await (const { event, data } of readSse(body, { signal, onBytes })) {
        const json = parseJson(data, 200);
        const { seq } = decoded(() => record(json, ""), 200);
        // One was lost on the way. A new connection starts with every price again.
        if (seq !== undefined && seq !== ++seen) throw new ApiError("stream_gap", MISSED);
        if (event === "quotes") {
          onQuotes(
            decoded(() => quoteBatch(json, ""), 200),
            first,
          );
          first = false;
        } else if (event === "bar.corrected" && !this.closing.signal.aborted) {
          this.handlers.onCorrected?.(decoded(() => barCorrection(json, ""), 200));
        }
      }
      throw new ApiError("stream_ended", LOST);
    } finally {
      clearTimeout(silence);
    }
  }

  private deliver(batch: QuoteBatch, state: FeedState, detail?: string): void {
    this.failures = 0;
    this.tell(state, detail);
    if (!this.closing.signal.aborted) this.handlers.onQuotes(batch);
  }

  private tell(state: FeedState, detail?: string): void {
    const news = `${state} ${detail ?? ""}`;
    if (this.closing.signal.aborted || news === this.told) return;
    this.told = news;
    this.handlers.onState(state, detail);
  }
}

/**
 * The last closes of shares abroad, which no backend streams. While others stream, `onCloses` alone
 * has them: they must not make a silent stream look alive, or name its source.
 */
export class CloseSubscription {
  private readonly closing = new AbortController();
  private readonly daily: DailyQuotes;
  private readonly symbols: readonly string[];
  private readonly handlers: QuoteStreamHandlers;

  constructor(daily: DailyQuotes, symbols: readonly string[], handlers: QuoteStreamHandlers) {
    this.daily = daily;
    this.symbols = symbols;
    this.handlers = handlers;
  }

  /** `alone`: nothing else tells the feed how it goes. */
  async start(alone: boolean): Promise<void> {
    const { signal } = this.closing;
    const tell = (state: FeedState, detail?: string) => {
      if (alone && !signal.aborted) this.handlers.onState(state, detail);
    };
    tell("connecting");
    let failures = 0;
    while (!signal.aborted) {
      try {
        const { quotes } = await this.daily.load(this.symbols, signal);
        if (signal.aborted) return;
        failures = 0;
        tell("delayed", LAST_CLOSE);
        this.handlers.onCloses?.(quotes);
      } catch (error) {
        failures += 1;
        tell("offline", error instanceof ApiError ? error.message : LOST);
      }
      await sleep(failures ? retryDelay(failures) : DAILY_EVERY_MS, signal);
    }
  }

  stop = (): void => this.closing.abort();
}
