import { ApiError, type QuoteStreamHandlers } from "../client";
import type { FeedState, QuoteBatch } from "../types";
import { sleep } from "./async";
import type { DailyQuotes } from "./daily-quotes";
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

const LOST = "Lost the live price stream. Trying again.";
const POLLED = "Prices refresh every 5 seconds. There are no live prices yet.";
const LAST_CLOSE = "Prices are the last daily close. There are no live prices yet.";

/** Doubles each time. Half of it is random, so many tabs don't come back at the same moment. */
export function retryDelay(failures: number, random = Math.random): number {
  const ceiling = Math.min(LONGEST_RETRY_MS, FIRST_RETRY_MS * 2 ** (failures - 1));
  return ceiling / 2 + (ceiling / 2) * random();
}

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
  private readonly query: string;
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
    this.query = `?symbols=${symbols.map(encodeURIComponent).join(",")}`;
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
        transport.json(`/api/v1/market/quotes${this.query}`, quoteBatch, { signal }),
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

  /** Resolves true after a long silence, to connect again at once. Any other end rejects. */
  private async readStream(): Promise<true> {
    const connection = new AbortController();
    const close = () => connection.abort();
    const { signal } = this.closing;
    signal.addEventListener("abort", close, { once: true });
    let silence = setTimeout(close, SILENCE_LIMIT_MS);
    const onBytes = () => {
      this.handlers.onAlive?.();
      clearTimeout(silence);
      silence = setTimeout(close, SILENCE_LIMIT_MS);
    };
    try {
      const path = `/api/v1/market/stream${this.query}`;
      const body = await this.transport.stream(path, { signal: connection.signal });
      for await (const { event, data } of readSse(body, { signal: connection.signal, onBytes })) {
        if (event !== "quotes") continue;
        const json = parseJson(data, 200);
        this.deliver(
          decoded(() => quoteBatch(json, ""), 200),
          "live",
        );
      }
      throw new ApiError("stream_ended", LOST);
    } catch (error) {
      if (!connection.signal.aborted || signal.aborted) throw error;
      this.tell("connecting");
      return true;
    } finally {
      clearTimeout(silence);
      signal.removeEventListener("abort", close);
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
