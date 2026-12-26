import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { HarnessApi } from "../client";
import type { BarCorrection, FeedState, Quote, QuoteBatch } from "../types";
import {
  dailyBars,
  eventStream,
  fakeBackend,
  json,
  META,
  notFound,
  symbolOf,
} from "./fake-backend";
import { createHttpApi } from "./index";
import { retryDelay } from "./quote-stream";

const quote = (last: number, time: string | number = "2026-12-21T10:00:00+05:30") => ({
  symbol: "TCS",
  last,
  open: 1,
  high: 2,
  low: 1,
  prev_close: 1,
  volume: 5,
  time,
});
const batch = (last: number, time?: string | number) => ({
  quotes: [quote(last, time)],
  meta: META,
});
const correction = {
  symbol: "TCS",
  interval: "1m",
  bar: { time: "2026-12-21T04:30:00Z", open: 10, high: 12, low: 9, close: 11, volume: 700 },
};

function listen(api: HarnessApi, symbols = ["TCS"]) {
  const states: [FeedState, string?][] = [];
  const batches: QuoteBatch[] = [];
  const corrected: BarCorrection[] = [];
  let alive = 0;
  const stop = api.streamQuotes(symbols, {
    onQuotes: (next) => void batches.push(next),
    onCorrected: (next) => void corrected.push(next),
    onAlive: () => void (alive += 1),
    onState: (state, detail) => void states.push(detail ? [state, detail] : [state]),
  });
  const names = () => states.map(([state]) => state);
  return { states, batches, corrected, stop, alive: () => alive, names };
}

const settle = (ms = 0) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => void vi.useFakeTimers({ now: Date.parse("2026-12-22T00:00:00Z") }));
afterEach(() => void vi.useRealTimers());

describe("the live stream", () => {
  it("goes live with the first prices and gives times in Unix ms", async () => {
    const stream = eventStream();
    const { fetch, paths } = fakeBackend(() => stream.response);
    const feed = listen(createHttpApi({ fetch }), ["TCS", "M&M"]);
    await settle();
    expect(feed.names()).toEqual(["connecting"]);
    stream.raw(": keep-alive\n\n");
    stream.send("quotes", batch(10));
    stream.send("quotes", batch(11, 1_798_000_000_000));
    await settle();
    expect(feed.names()).toEqual(["connecting", "live"]);
    expect(feed.batches.map(({ quotes }) => quotes[0]?.time)).toEqual([
      Date.parse("2026-12-21T04:30:00Z"),
      1_798_000_000_000,
    ]);
    expect(paths()).toEqual(["/api/v1/market/stream?symbols=TCS,M%26M"]);
    feed.stop();
  });

  it("connects again after a drop, waiting longer each time", async () => {
    const first = eventStream();
    const last = eventStream();
    const replies = [first.response, new TypeError("down"), new TypeError("down"), last.response];
    const { fetch, calls } = fakeBackend(() => replies.shift() ?? "hang");
    const feed = listen(createHttpApi({ fetch }));
    first.send("quotes", batch(10));
    await settle();
    first.fail();
    await settle();
    expect(feed.states.at(-1)).toEqual(["offline", expect.stringMatching(/Trying again/)]);
    await settle(1000);
    expect(calls).toHaveLength(2);
    await settle(2000);
    expect(calls).toHaveLength(3);
    await settle(4000);
    last.send("quotes", batch(12));
    await settle();
    expect(calls).toHaveLength(4);
    expect(feed.states.at(-1)).toEqual(["live"]);
    expect(feed.names().filter((name) => name === "connecting")).toHaveLength(4);
    feed.stop();
  });

  it("asks for a long list in streams of at most 500 symbols, which count as one", async () => {
    const names = Array.from({ length: 501 }, (_, n) => `X${n}`);
    const streams = Array.from({ length: 4 }, eventStream);
    const { fetch, calls, paths } = fakeBackend(
      () => streams[calls.length - 1]?.response ?? "hang",
    );
    const feed = listen(createHttpApi({ fetch }), names);
    await settle();
    const asked = () => paths().map((path) => path.split("=")[1]?.split(","));
    expect(asked()).toEqual([names.slice(0, 500), ["X500"]]);
    streams[0]?.send("quotes", batch(1));
    await settle();
    expect([feed.names(), feed.batches]).toEqual([["connecting"], []]);
    streams[1]?.send("quotes", batch(2));
    await settle();
    expect(feed.names()).toEqual(["connecting", "live"]);
    expect(feed.batches.map(({ quotes }) => quotes[0]?.last)).toEqual([1, 2]);
    // One lost part starts both again, so no price goes on next to others that stand still.
    streams[1]?.fail();
    await settle();
    expect(feed.names().at(-1)).toBe("offline");
    expect(streams[0]?.state.cancelled).toBe(true);
    await settle(1000);
    expect(asked().slice(2)).toEqual([names.slice(0, 500), ["X500"]]);
    streams[2]?.send("quotes", batch(3));
    streams[3]?.send("quotes", batch(4));
    await settle();
    expect(feed.names().at(-1)).toBe("live");
    feed.stop();
    await settle();
    expect(streams.slice(2).map(({ state }) => state.cancelled)).toEqual([true, true]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("treats a bad price or a mistaken unit as a fault, not as a price", async () => {
    for (const bad of [{ quotes: [{ symbol: "TCS" }], meta: META }, batch(1, 1_798_000_000)]) {
      const stream = eventStream();
      const { fetch } = fakeBackend(() => stream.response);
      const feed = listen(createHttpApi({ fetch }));
      stream.send("quotes", bad);
      await settle();
      expect(feed.batches).toEqual([]);
      expect(feed.names().at(-1)).toBe("offline");
      feed.stop();
    }
  });

  it("connects again when a number is missing, and keeps the prices it has", async () => {
    const streams = [eventStream(), eventStream()];
    const { fetch, calls } = fakeBackend(() => streams[calls.length - 1]?.response ?? "hang");
    const feed = listen(createHttpApi({ fetch }));
    streams[0]?.send("quotes", { seq: 1, ...batch(10) });
    streams[0]?.send("bar.corrected", { seq: 2, ...correction });
    streams[0]?.send("bar.corrected", { seq: 4, ...correction });
    streams[0]?.send("quotes", { seq: 5, ...batch(11) });
    await settle();
    expect(streams[0]?.state.cancelled).toBe(true);
    expect(feed.states.at(-1)).toEqual(["offline", expect.stringMatching(/Catching up/)]);
    // Nothing from the broken stream counts any more.
    expect([feed.batches.length, feed.corrected.length]).toEqual([1, 1]);
    await settle(1000);
    expect(calls).toHaveLength(2);
    streams[1]?.send("quotes", { seq: 1, ...batch(12) });
    await settle();
    expect(feed.states.at(-1)).toEqual(["live"]);
    expect(feed.batches.map(({ quotes }) => quotes[0]?.last)).toEqual([10, 12]);
    feed.stop();
  });

  it("takes a corrected one-minute bar, with its time in Unix seconds", async () => {
    const stream = eventStream();
    const { fetch, calls } = fakeBackend(() => stream.response);
    const feed = listen(createHttpApi({ fetch }));
    stream.send("quotes", { seq: 1, ...batch(10) });
    stream.send("bar.corrected", { seq: 2, ...correction, symbol: "NSE:TCS" });
    await settle();
    expect(feed.corrected).toEqual([
      {
        symbol: "TCS",
        interval: "1m",
        bar: {
          time: Date.parse("2026-12-21T04:30:00Z") / 1000,
          open: 10,
          high: 12,
          low: 9,
          close: 11,
          volume: 700,
        },
      },
    ]);
    expect(calls).toHaveLength(1);
    feed.stop();
  });

  it("counts the numbers of each part of a long list on its own", async () => {
    const names = Array.from({ length: 501 }, (_, n) => `X${n}`);
    const streams = [eventStream(), eventStream()];
    const { fetch, calls } = fakeBackend(() => streams[calls.length - 1]?.response ?? "hang");
    const feed = listen(createHttpApi({ fetch }), names);
    await settle();
    for (const seq of [1, 2])
      for (const part of streams) part.send("quotes", { seq, ...batch(seq) });
    await settle();
    expect(feed.names()).toEqual(["connecting", "live"]);
    expect(feed.batches).toHaveLength(4);
    feed.stop();
  });

  it("connects again when the connection goes silent", async () => {
    const streams = [eventStream(), eventStream()];
    const { fetch, calls } = fakeBackend(() => streams[calls.length - 1]?.response ?? "hang");
    const feed = listen(createHttpApi({ fetch }));
    streams[0]?.send("quotes", batch(1));
    await settle(59_000);
    streams[0]?.raw(": ping\n\n");
    await settle();
    expect(feed.alive()).toBe(2);
    await settle(59_000);
    expect(calls).toHaveLength(1);
    await settle(1001);
    expect(streams[0]?.state.cancelled).toBe(true);
    expect(calls).toHaveLength(2);
    expect(feed.names()).toEqual(["connecting", "live", "connecting"]);
    feed.stop();
  });

  it("leaves nothing behind after stop, whatever it was doing", async () => {
    const live = eventStream();
    const situations = [live.response, "hang" as const, new TypeError("down")];
    for (const reply of situations) {
      const { fetch, calls } = fakeBackend(() => reply);
      const feed = listen(createHttpApi({ fetch }));
      if (reply === live.response) live.send("quotes", batch(1));
      await settle();
      const seen = [feed.states.length, feed.batches.length];
      feed.stop();
      feed.stop();
      await settle();
      expect(vi.getTimerCount()).toBe(0);
      await settle(120_000);
      expect([feed.states.length, feed.batches.length]).toEqual(seen);
      expect(calls).toHaveLength(1);
    }
    expect(live.state.cancelled).toBe(true);
  });

  it("does nothing for an empty list", () => {
    const { fetch, calls } = fakeBackend(() => "hang");
    const feed = listen(createHttpApi({ fetch }), []);
    feed.stop();
    expect([calls, feed.states]).toEqual([[], []]);
  });

  it("waits between half and all of a doubling time, up to 30 seconds", () => {
    expect([1, 2, 3, 20].map((n) => retryDelay(n, () => 1))).toEqual([1000, 2000, 4000, 30_000]);
    expect(retryDelay(20, () => 0)).toBe(15_000);
  });
});

describe("without a stream", () => {
  it("asks the quotes endpoint every 5 seconds", async () => {
    const { fetch, paths } = fakeBackend(({ path }) =>
      path.includes("/quotes") ? json(batch(10)) : notFound(),
    );
    const feed = listen(createHttpApi({ fetch }));
    await settle(10_000);
    expect(feed.states).toEqual([
      ["connecting"],
      ["delayed", expect.stringMatching(/every 5 seconds/)],
    ]);
    expect(feed.batches).toHaveLength(3);
    expect(paths().filter((path) => path.includes("/stream"))).toHaveLength(1);
    feed.stop();
  });

  it("uses the last daily closes, once a minute, and keeps them between subscriptions", async () => {
    const { fetch, paths } = fakeBackend(({ path }) => {
      if (!path.includes("/bars/")) return notFound();
      const symbol = symbolOf(path);
      if (symbol === "BAD") return json({}, 500);
      return json(dailyBars(symbol, symbol === "NEW" ? [5] : [8, 9, 12]));
    });
    const api = createHttpApi({ fetch });
    const feed = listen(api, ["TCS", "BAD", "NEW"]);
    await settle();
    expect(feed.states).toEqual([
      ["connecting"],
      ["delayed", "Prices are the last daily close. There are no live prices yet."],
    ]);
    expect(feed.batches[0]?.quotes).toEqual([
      {
        symbol: "TCS",
        last: 12,
        open: 11,
        high: 14,
        low: 10,
        prev_close: 9,
        volume: 1002,
        time: Date.parse("2026-12-21T15:30:00+05:30"),
        is_close: true,
        source: "NSE",
      },
    ]);
    const tcs = () => paths().filter((path) => path.includes("/TCS")).length;
    const again = listen(api, ["TCS"]);
    feed.stop();
    await settle();
    expect(again.batches).toHaveLength(1);
    expect(tcs()).toBe(1);
    await settle(60_000);
    expect(tcs()).toBe(2);
    expect(paths().filter((path) => !path.includes("/bars/"))).toHaveLength(2);
    again.stop();
  });

  it("is offline when no symbol can be read", async () => {
    const { fetch } = fakeBackend(({ path }) =>
      path.includes("/bars/") ? new TypeError("down") : notFound(),
    );
    const feed = listen(createHttpApi({ fetch }));
    await settle();
    expect(feed.states.at(-1)).toEqual(["offline", expect.stringMatching(/isn't answering/)]);
    feed.stop();
  });
});

describe("shares abroad, which nobody streams", () => {
  const US = "NYSE:HARBYLUX";
  const usBars = () => ({
    ...dailyBars(US, [49, 50]),
    currency: "USD",
    meta: { ...META, source: "Made-up US prices", synthetic: true },
  });

  it("come as their last close beside the live stream, and never as a part of it", async () => {
    const stream = eventStream();
    const { fetch, paths } = fakeBackend(({ path }) =>
      path.includes("/bars/") ? json(usBars()) : stream.response,
    );
    const closes: Quote[] = [];
    const states: string[] = [];
    const batches: QuoteBatch[] = [];
    const stop = createHttpApi({ fetch }).streamQuotes(["TCS", US], {
      onQuotes: (next) => void batches.push(next),
      onCloses: (next) => void closes.push(...next),
      onState: (state) => void states.push(state),
    });
    await settle();
    expect(closes).toMatchObject([
      { symbol: US, last: 50, prev_close: 49, is_close: true, quality: "simulated" },
    ]);
    expect(batches).toEqual([]);
    expect(states).toEqual(["connecting"]);
    expect(paths().filter((path) => path.includes("/stream"))).toEqual([
      "/api/v1/market/stream?symbols=TCS",
    ]);
    await settle(60_000);
    expect(paths().filter((path) => path.includes("/bars/"))).toHaveLength(2);
    stop();
  });

  it("say themselves how it goes when nothing else is watched", async () => {
    let works = false;
    const { fetch, paths } = fakeBackend(() =>
      works ? json(usBars()) : json({ error: { code: "internal", message: "Broken" } }, 500),
    );
    const feed = listen(createHttpApi({ fetch }), [US]);
    await settle();
    expect(feed.names()).toEqual(["connecting", "offline"]);
    works = true;
    await settle(1000);
    expect(feed.states.at(-1)).toEqual([
      "delayed",
      "Prices are the last daily close. There are no live prices yet.",
    ]);
    expect(paths().every((path) => path.includes("/bars/"))).toBe(true);
    feed.stop();
  });
});
