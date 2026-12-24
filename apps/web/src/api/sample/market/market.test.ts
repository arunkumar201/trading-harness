import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { TIMEFRAMES, type Bar, type Quote, type QuoteBatch, type Timeframe } from "../../types";
import type { SampleApiOptions } from "../index";
import { TUESDAY, testApi, testClock, ticket } from "../testing";
import { clockAt, isoDate, sessionAt } from "./session";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

const sessionOf = (bars: Bar[], day: number) =>
  bars.filter((bar) => sessionAt(bar.time * 1000) === day);

const merge = (bars: Bar[]) => ({
  open: bars[0]?.open,
  high: Math.max(...bars.map((bar) => bar.high)),
  low: Math.min(...bars.map((bar) => bar.low)),
  close: bars.at(-1)?.close,
  volume: bars.reduce((sum, bar) => sum + bar.volume, 0),
});

const gap = (nse = 0, bse = 0) => Math.abs(bse / nse - 1);

const barsOf = async (options: SampleApiOptions, timeframe: Timeframe = "1d") =>
  (await testApi(options).getBars("SBIN", timeframe)).bars;
const barsAt = (now: number, timeframe: Timeframe) => barsOf({ now: () => now }, timeframe);

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it("has about 60 known large caps on NSE, all marked as simulated", async () => {
  const { instruments, meta } = await testApi().listInstruments();
  const symbols = instruments
    .filter(({ exchange }) => exchange === "NSE")
    .map(({ symbol }) => symbol);
  expect(new Set(symbols).size).toBe(symbols.length);
  expect(symbols.length).toBeGreaterThanOrEqual(58);
  expect(symbols).toEqual(
    expect.arrayContaining([
      "RELIANCE",
      "TCS",
      "INFY",
      "HDFCBANK",
      "ICICIBANK",
      "SBIN",
      "ITC",
      "LT",
    ]),
  );
  expect(meta).toMatchObject({
    synthetic: true,
    source: "Sample market (simulated in your browser)",
  });
});

it("lists every company on BSE too, after all the NSE listings", async () => {
  const { instruments } = await testApi().listInstruments();
  const half = instruments.length / 2;
  expect(instruments.slice(half)).toEqual(
    instruments
      .slice(0, half)
      .map((nse) => ({ ...nse, symbol: `BSE:${nse.symbol}`, exchange: "BSE" })),
  );
});

it("keeps a BSE price close to the NSE one, on far fewer shares, but not the same", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const names = ["RELIANCE", "MARUTI", "IOC"];
  const latest = new Map<string, Quote>();
  const stop = api.streamQuotes(
    names.flatMap((name) => [name, `BSE:${name}`]),
    {
      onQuotes: ({ quotes }) => quotes.forEach((quote) => latest.set(quote.symbol, quote)),
      onState: () => {},
    },
  );
  let different = 0;
  for (let i = 0; i < 2000; i++) {
    clock.forward(250);
    vi.advanceTimersByTime(250);
    for (const name of names) {
      const [nse, bse] = [latest.get(name)?.last, latest.get(`BSE:${name}`)?.last];
      expect(gap(nse, bse)).toBeLessThan(0.006);
      if (nse !== bse) different++;
    }
  }
  stop();
  expect(different).toBeGreaterThan(1000);
  for (const name of names) {
    expect(latest.get(`BSE:${name}`)?.volume).toBeLessThan((latest.get(name)?.volume ?? 0) / 4);
    for (const frame of ["1d", "5m"] as const) {
      const nse = (await api.getBars(name, frame)).bars;
      const bse = (await api.getBars(`BSE:${name}`, frame)).bars;
      expect(bse.map(({ time }) => time)).toEqual(nse.map(({ time }) => time));
      nse.forEach(({ close }, i) => expect(gap(close, bse[i]?.close)).toBeLessThan(0.006));
    }
  }
});

it("makes the same history from the same seed and another from another seed", async () => {
  expect(await barsOf({ seed: 7 })).toEqual(await barsOf({ seed: 7 }));
  expect(await barsOf({ seed: 7 })).not.toEqual(await barsOf({ seed: 8 }));
});

it("keeps finished days the same when the calendar moves on", async () => {
  const nextDay = await barsAt(TUESDAY + 24 * HOUR, "1d");
  const finished = (await barsAt(TUESDAY, "1d")).slice(1, -1);
  expect(nextDay.slice(0, finished.length)).toEqual(finished);
  const later = new Map((await barsAt(TUESDAY + 24 * HOUR, "5m")).map((bar) => [bar.time, bar]));
  const yesterday = sessionOf(await barsAt(TUESDAY, "5m"), sessionAt(TUESDAY) - 1);
  expect(yesterday).toHaveLength(75);
  for (const bar of yesterday) expect(later.get(bar.time)).toEqual(bar);
});

it("has three years of plausible daily bars, weekdays only", async () => {
  const api = testApi();
  for (const { symbol } of (await api.listInstruments()).instruments) {
    const { bars } = await api.getBars(symbol, "1d");
    expect(bars).toHaveLength(757);
    bars.forEach((bar, i) => {
      const weekday = new Date(bar.time * 1000).getUTCDay();
      const ordered =
        bar.low <= Math.min(bar.open, bar.close) && bar.high >= Math.max(bar.open, bar.close);
      const previous = bars[i - 1];
      const calm = !previous || Math.abs(bar.close / previous.close - 1) < 0.1;
      const onTick = Math.abs(bar.close * 20 - Math.round(bar.close * 20)) < 1e-6;
      const fine = weekday > 0 && weekday < 6 && bar.time % 86_400 === 0;
      if (!(fine && ordered && calm && onTick && bar.volume > 0 && bar.low > 0)) {
        throw new Error(`${symbol} has a bad bar: ${JSON.stringify(bar)}`);
      }
    });
  }
});

it.each(["RELIANCE", "IOC", "BSE:MARUTI"])(
  "adds up %s the same in every timeframe",
  async (symbol) => {
    const api = testApi();
    const series = Object.fromEntries(
      await Promise.all(
        TIMEFRAMES.map(async (frame) => [frame, (await api.getBars(symbol, frame)).bars] as const),
      ),
    );
    const daily = series["1d"] ?? [];
    for (const day of daily.slice(-5)) {
      const { time, ...whole } = day;
      for (const frame of ["1m", "5m", "15m", "1h"]) {
        expect(merge(sessionOf(series[frame] ?? [], time / 86_400))).toEqual(whole);
      }
    }
    const week = series["1w"]?.at(-2);
    const days = daily.filter(
      (bar) => week && bar.time >= week.time && bar.time < week.time + 604_800,
    );
    expect(days).toHaveLength(5);
    expect(week).toEqual({ time: days[0]?.time, ...merge(days) });
  },
);

it("keeps past sessions between 09:15 and 15:30 and never shows the future", async () => {
  const { bars } = await testApi().getBars("LT", "1m");
  const yesterday = sessionOf(bars, sessionAt(TUESDAY) - 1);
  expect(yesterday).toHaveLength(375);
  expect(new Date((yesterday[0]?.time ?? 0) * 1000).toISOString()).toBe("2026-12-21T03:45:00.000Z");
  expect(new Date((yesterday.at(-1)?.time ?? 0) * 1000).toISOString()).toBe(
    "2026-12-21T09:59:00.000Z",
  );
  expect(bars.at(-1)?.time).toBe(Math.floor(TUESDAY / MINUTE) * 60);
});

it("agrees with the live quote in every timeframe after many ticks", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  let quote: Quote | undefined;
  const stop = api.streamQuotes(["INFY"], {
    onQuotes: ({ quotes }) => (quote = quotes[0]),
    onState: () => {},
  });
  for (let i = 0; i < 2000; i++) {
    clock.forward(250);
    vi.advanceTimersByTime(250);
  }
  for (const frame of TIMEFRAMES) {
    expect((await api.getBars("INFY", frame)).bars.at(-1)?.close).toBe(quote?.last);
  }
  const today = (await api.getBars("INFY", "1d")).bars.at(-1);
  expect(today).toMatchObject({ open: quote?.open, high: quote?.high, low: quote?.low });
  expect(today?.volume).toBe(quote?.volume);
  stop();
  expect(vi.getTimerCount()).toBe(0);
});

it("sends every symbol first, then changes, the same to all", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const first: QuoteBatch[] = [];
  const second: QuoteBatch[] = [];
  const states: string[] = [];
  const names = ["RELIANCE", "TCS", "ITC", "NOPE"];
  const handlers = (batches: QuoteBatch[]) => ({
    onQuotes: (batch: QuoteBatch) => batches.push(batch),
    onState: (state: string) => states.push(state),
  });
  const stop = api.streamQuotes(names, handlers(first));
  expect(first[0]?.quotes.map(({ symbol }) => symbol)).toEqual(["RELIANCE", "TCS", "ITC"]);
  expect(states).toEqual(["live"]);
  const stopSecond = api.streamQuotes(names, handlers(second));
  for (let i = 0; i < 40; i++) {
    clock.forward(250);
    vi.advanceTimersByTime(250);
  }
  expect(first.length).toBeGreaterThan(10);
  expect(first.slice(1)).toEqual(second.slice(1));
  for (const { last } of first.flatMap(({ quotes }) => quotes)) {
    expect(Math.abs(last * 20 - Math.round(last * 20))).toBeLessThan(1e-6);
  }
  const heard = first.length;
  stop();
  clock.forward(5000);
  vi.advanceTimersByTime(5000);
  expect(first).toHaveLength(heard);
  stopSecond();
});

it.each([
  ["a Sunday", Date.UTC(2026, 11, 20, 8), "2026-12-18"],
  ["Tuesday at 02:00 IST", Date.UTC(2026, 11, 21, 20, 30), "2026-12-21"],
  ["Tuesday at 21:00 IST", Date.UTC(2026, 11, 22, 15, 30), "2026-12-22"],
])("stays open on %s, on a day that has a session", async (_, now, day) => {
  const api = testApi({ now: () => now });
  const seen = new Set<number>();
  const stop = api.streamQuotes(["ITC"], {
    onQuotes: ({ quotes }) => {
      for (const { last, time } of quotes) {
        seen.add(last);
        expect(isoDate(Math.floor((time + 5.5 * HOUR) / (24 * HOUR)))).toBe(day);
      }
    },
    onState: () => {},
  });
  vi.advanceTimersByTime(60_000);
  stop();
  expect(seen.size).toBeGreaterThan(2);
  const { bars, meta } = await api.getBars("ITC", "1d");
  expect(meta.as_of).toBe(day);
  expect(isoDate((bars.at(-1)?.time ?? 0) / 86_400)).toBe(day);
});

it("opens a new session when the next one starts", async () => {
  const clock = testClock(Date.UTC(2026, 11, 22, 17));
  const api = testApi({ now: clock.now });
  const before = (await api.getBars("TCS", "1d")).bars;
  clock.forward(11 * HOUR);
  const after = (await api.getBars("TCS", "1d")).bars;
  expect((after.at(-1)?.time ?? 0) - (before.at(-1)?.time ?? 0)).toBe(86_400);
  expect(Math.abs((after.at(-2)?.close ?? 0) / (before.at(-1)?.close ?? 1) - 1)).toBeLessThan(0.02);
});

it("moves prices for someone who only polls", async () => {
  const clock = testClock();
  const api = testApi({ now: clock.now });
  const seen = new Set<number>();
  for (let i = 0; i < 10; i++) {
    clock.forward(5000);
    seen.add((await api.getScreener()).rows[0]?.last ?? 0);
  }
  expect(seen.size).toBeGreaterThan(3);
});

it("stands still at the last minute of the date once it is over", () => {
  const session = sessionAt(TUESDAY);
  expect(clockAt(TUESDAY + 20 * HOUR, session)).toMatchObject({ minute: 884 });
});

it("has a made-up index, called Sample, with a daily chart and no orders", async () => {
  const api = testApi();
  const { instruments, indices } = await api.listInstruments();
  expect(indices?.map(({ symbol, name }) => [symbol, name])).toEqual([
    ["INDEX:SAMPLE", "Sample Market Index"],
  ]);
  expect(instruments.some(({ symbol }) => symbol.startsWith("INDEX:"))).toBe(false);

  const [index] = (await api.getIndices()).indices;
  const { bars, meta } = await api.getBars("INDEX:SAMPLE", "1d");
  expect(index).toMatchObject({ synthetic: true, level: bars.at(-1)?.close });
  expect(meta.synthetic).toBe(true);
  expect(bars.length).toBeGreaterThan(700);
  expect(bars.every(({ open, high, low, close }) => low <= open && close <= high)).toBe(true);
  await expect(api.getBars("INDEX:SAMPLE", "5m")).rejects.toMatchObject({
    code: "unsupported_timeframe",
  });
  const order = await api.placeOrder(ticket({ symbol: "INDEX:SAMPLE" }));
  expect(order.status).toBe("REJECTED");
  expect(order.reason).toMatch(/SAMPLE is a market index.*can't be bought or sold/);
});
