import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { QuoteStreamHandlers } from "@/api/client";
import type { BarCorrection } from "@/api/types";
import { fakeApi, makeQuote, SAMPLE_META } from "@/test/render";

import { LiveFeed } from "./feed";
import { QuoteStore } from "./quote-store";

const NOW = Date.parse("2026-12-22T10:00:00+05:30");
const REAL_META = { ...SAMPLE_META, synthetic: false };

beforeEach(() => vi.useFakeTimers({ now: NOW }));
afterEach(() => vi.useRealTimers());

/** A feed on a backend that says only what the test makes it say. */
function open(symbols = ["TCS"]) {
  const subscriptions: QuoteStreamHandlers[] = [];
  const api = fakeApi({
    streamQuotes: (_, handlers) => {
      subscriptions.push(handlers);
      return () => {};
    },
  });
  const feed = new LiveFeed(api, new QuoteStore((run) => run()));
  feed.watch(symbols);
  vi.advanceTimersByTime(50);
  const send = (last: number, extra = {}, meta = SAMPLE_META) =>
    subscriptions
      .at(-1)
      ?.onQuotes({ quotes: [makeQuote("TCS", last, { time: Date.now(), ...extra })], meta });
  const ping = () => subscriptions.at(-1)?.onAlive?.();
  const say = (...args: Parameters<QuoteStreamHandlers["onState"]>) =>
    subscriptions.at(-1)?.onState(...args);
  const correct = (correction: BarCorrection) => subscriptions.at(-1)?.onCorrected?.(correction);
  const closes = (symbol: string, last: number) =>
    subscriptions.at(-1)?.onCloses?.([makeQuote(symbol, last, { is_close: true })]);
  return { feed, send, say, ping, correct, closes, status: () => feed.status.getState() };
}

describe("a feed that stops", () => {
  it("is called stopped once the stream says nothing at all, though the connection stays open", () => {
    const { feed, send, say, status } = open();
    say("live");
    send(100);
    vi.advanceTimersByTime(3000);
    send(101);
    // The backend writes every 2 seconds, so one that comes late is no fault.
    vi.advanceTimersByTime(3000);
    expect(status().state).toBe("live");
    expect(feed.staleFor("TCS")).toBeNull();
    // 5 seconds after the last thing that came.
    vi.advanceTimersByTime(2000);
    expect(status()).toMatchObject({
      state: "stopped",
      detail: expect.stringMatching(/may be old/),
    });
    expect(feed.staleFor("TCS")).toBeGreaterThanOrEqual(4000);
    send(102);
    expect(status()).toMatchObject({ state: "live", detail: null });
    expect(feed.staleFor("TCS")).toBeNull();
  });

  it("is not called stopped for one quiet stock while the stream shows signs of life", () => {
    const { feed, send, say, ping, status } = open();
    say("live");
    send(100);
    for (let second = 1; second <= 45; second++) {
      vi.advanceTimersByTime(1000);
      if (second % 2 === 0) ping();
      expect(status().state).toBe("live");
    }
    expect(feed.staleFor("TCS")).toBeNull();
    // The price itself still says how old it is, in time.
    for (let second = 46; second <= 61; second++) {
      vi.advanceTimersByTime(1000);
      if (second % 2 === 0) ping();
    }
    expect(status().state).toBe("live");
    expect(feed.staleFor("TCS")).toBeGreaterThanOrEqual(60_000);
  });

  it("is called stopped when the source calls every one of several prices stale", () => {
    const { send, say, ping, status } = open(["ITC", "TCS"]);
    say("live");
    send(100);
    send(200, { symbol: "ITC" });
    send(100, { quality: "stale" });
    expect(status().state).toBe("live");
    send(200, { symbol: "ITC", quality: "stale" });
    ping();
    expect(status().state).toBe("stopped");
    send(101);
    expect(status().state).toBe("live");
  });

  it("is called stopped too while the closes of shares abroad stand beside the stale prices", () => {
    const { feed, send, say, closes, status } = open(["ITC", "NYSE:HARBYLUX", "TCS"]);
    say("live");
    closes("NYSE:HARBYLUX", 50);
    expect(feed.quotes.get("NYSE:HARBYLUX")?.last).toBe(50);
    // They say nothing of where the live prices are from.
    expect(status().meta).toBeNull();
    send(100, { quality: "stale" });
    send(200, { symbol: "ITC", quality: "stale" });
    expect(status().state).toBe("stopped");
  });

  it("is not called stopped because the only stock it follows is stale", () => {
    const { send, say, status } = open();
    say("live");
    send(100, { quality: "stale" });
    expect(status().state).toBe("live");
  });

  it("leaves no clock running after close", () => {
    const { feed } = open();
    feed.close();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("the age of a price", () => {
  it("shows after a minute on a feed that goes on with other stocks", () => {
    const { feed, send, say } = open(["ITC", "TCS"]);
    say("live");
    send(100);
    for (let second = 0; second < 61; second++) {
      send(200 + second, { symbol: "ITC" });
      if (second === 58) expect(feed.staleFor("TCS")).toBeNull();
      vi.advanceTimersByTime(1000);
    }
    expect(feed.staleFor("TCS")).toBeGreaterThanOrEqual(60_000);
  });

  it("counts from the exchange's time for a real price, and from its arrival for a made-up one", () => {
    const old = { time: NOW - 600_000 };
    const real = open();
    real.say("live");
    real.send(100, old, REAL_META);
    vi.advanceTimersByTime(1000);
    expect(real.feed.staleFor("TCS")).toBeGreaterThanOrEqual(600_000);
    const sample = open();
    sample.say("live");
    sample.send(100, old);
    vi.advanceTimersByTime(1000);
    expect(sample.feed.staleFor("TCS")).toBeNull();
  });

  it("shows at once when the source calls the price stale, and never for a day's close", () => {
    const { feed, send, say } = open();
    say("live");
    send(100, { quality: "stale" });
    expect(feed.staleFor("TCS")).toBe(0);
    send(101, { is_close: true });
    vi.advanceTimersByTime(120_000);
    expect(feed.staleFor("TCS")).toBeNull();
  });
});

describe("recoveries", () => {
  it("counts a lost connection once, when prices are back", () => {
    const { send, say, status } = open();
    say("connecting");
    say("live");
    send(100);
    expect(status().recoveries).toBe(0);
    say("offline", "Lost");
    say("connecting");
    say("offline", "Lost");
    expect(status().recoveries).toBe(0);
    say("live");
    send(101);
    send(102);
    expect(status().recoveries).toBe(1);
  });

  it("counts a long silence, but not a new list of symbols", () => {
    const { feed, send, say, status } = open();
    say("live");
    send(100);
    feed.watch(["ITC"]);
    vi.advanceTimersByTime(50);
    say("connecting");
    say("live");
    send(101);
    vi.advanceTimersByTime(5000);
    send(102);
    expect(status().recoveries).toBe(0);
    vi.advanceTimersByTime(60_000);
    send(103);
    expect(status().recoveries).toBe(1);
  });
});

it("passes a corrected bar on to whoever listens", () => {
  const { feed, correct } = open();
  const heard: string[] = [];
  const stop = feed.subscribeCorrections(({ symbol }) => heard.push(symbol));
  const bar = { time: 0, open: 1, high: 1, low: 1, close: 1, volume: 1 };
  correct({ symbol: "TCS", interval: "1m", bar });
  stop();
  correct({ symbol: "TCS", interval: "1m", bar });
  expect(heard).toEqual(["TCS"]);
});

it("forgets the price of a symbol that nobody watches any more", () => {
  let handlers: QuoteStreamHandlers | undefined;
  const api = fakeApi({
    streamQuotes: (_, next) => {
      handlers = next;
      return () => {};
    },
  });
  const feed = new LiveFeed(api, new QuoteStore((run) => run()));
  feed.watch(["TCS"]);
  const stop = feed.watch(["ITC"]);
  vi.advanceTimersByTime(100);
  handlers?.onQuotes({ quotes: [makeQuote("TCS", 100), makeQuote("ITC", 105)], meta: SAMPLE_META });
  stop();
  vi.advanceTimersByTime(100);
  expect(feed.quotes.get("TCS")?.last).toBe(100);
  expect(feed.quotes.get("ITC")).toBeUndefined();
});
