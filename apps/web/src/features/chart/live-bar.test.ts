import { describe, expect, it } from "vitest";

import { makeQuote } from "@/test/render";

import { ChartModel } from "./chart-model";
import { day, ist, makeBar } from "./fixtures";
import { applyQuote, keepNewerBars, tradedSince } from "./live-bar";

const quoteAt = (moment: string, last: number, volume: number, extra = {}) =>
  makeQuote("TCS", last, { time: ist(moment) * 1000, volume, ...extra });

describe("tradedSince", () => {
  it("counts the difference within a session", () => {
    const before = quoteAt("2026-12-22T10:00", 100, 500);
    expect(tradedSince(before, quoteAt("2026-12-22T10:01", 100, 620))).toBe(120);
  });

  it("counts the whole total when a new session has begun", () => {
    const before = quoteAt("2026-12-21T15:29", 100, 9000);
    expect(tradedSince(before, quoteAt("2026-12-22T09:15", 100, 40))).toBe(40);
  });

  it("counts nothing without an earlier quote or when the total is corrected down", () => {
    const quote = quoteAt("2026-12-22T10:00", 100, 500);
    expect(tradedSince(null, quote)).toBe(0);
    expect(tradedSince(quote, quoteAt("2026-12-22T10:01", 100, 450))).toBe(0);
  });
});

describe("applyQuote", () => {
  it("moves the last intraday bar and adds the shares traded since", () => {
    const last = makeBar(ist("2026-12-22T10:00"), 100, { volume: 50 });
    const before = quoteAt("2026-12-22T10:01", 100, 500);
    const next = applyQuote(last, before, quoteAt("2026-12-22T10:04", 104, 530), "5m");
    expect(next).toEqual({
      isNew: false,
      bar: { time: last.time, open: 100, high: 104, low: 99, close: 104, volume: 80 },
    });
  });

  it("starts a new intraday bar at its own time, also after quiet minutes", () => {
    const last = makeBar(ist("2026-12-22T10:00"), 100);
    const before = quoteAt("2026-12-22T10:04", 100, 500);
    const next = applyQuote(last, before, quoteAt("2026-12-22T10:17", 103, 530), "5m");
    expect(next).toEqual({
      isNew: true,
      bar: {
        time: ist("2026-12-22T10:15"),
        open: 103,
        high: 103,
        low: 103,
        close: 103,
        volume: 30,
      },
    });
  });

  it("keeps hourly bars on the 09:15 grid of the exchange", () => {
    const last = makeBar(ist("2026-12-21T15:15"), 100);
    const next = applyQuote(last, null, quoteAt("2026-12-22T10:20", 101, 10), "1h");
    expect(next?.bar.time).toBe(ist("2026-12-22T10:15"));
  });

  it("uses the session total and range for a daily bar of the same day in India", () => {
    const last = makeBar(day("2026-12-22"), 100, { volume: 50 });
    // 00:10 IST is still the day before in UTC.
    const quote = quoteAt("2026-12-22T00:10", 102, 700, { high: 106, low: 97 });
    expect(applyQuote(last, null, quote, "1d")).toEqual({
      isNew: false,
      bar: { time: last.time, open: 100, high: 106, low: 97, close: 102, volume: 700 },
    });
  });

  it("starts a daily bar from the session's own open, high and low", () => {
    const last = makeBar(day("2026-12-21"), 100);
    const quote = quoteAt("2026-12-22T09:20", 102, 700, { open: 101, high: 103, low: 98 });
    expect(applyQuote(last, null, quote, "1d")).toEqual({
      isNew: true,
      bar: { time: day("2026-12-22"), open: 101, high: 103, low: 98, close: 102, volume: 700 },
    });
  });

  it.each([
    ["Monday", "2026-12-21", "2026-12-28"],
    ["Friday", "2026-12-25", "2027-01-01"],
  ])("follows weekly bars dated on a %s", (_, label, nextLabel) => {
    const last = makeBar(day(label), 100);
    const same = applyQuote(last, null, quoteAt("2026-12-24T11:00", 101, 10), "1w");
    const next = applyQuote(last, null, quoteAt("2026-12-28T11:00", 101, 10), "1w");
    expect(same).toMatchObject({ isNew: false, bar: { time: day(label) } });
    expect(next).toMatchObject({ isNew: true, bar: { time: day(nextLabel), volume: 10 } });
  });

  it("uses the session's own open, high and low for a weekly bar", () => {
    const quote = quoteAt("2026-12-21T14:00", 102, 700, { open: 101, high: 109, low: 95 });
    const before = makeBar(day("2026-12-14"), 100);
    expect(applyQuote(before, null, quote, "1w")?.bar).toMatchObject({
      open: 101,
      high: 109,
      low: 95,
    });
    const same = makeBar(day("2026-12-21"), 100);
    expect(applyQuote(same, null, quote, "1w")?.bar).toMatchObject({
      open: 100,
      high: 109,
      low: 95,
    });
  });

  it("ignores a quote that is older than the last bar", () => {
    const last = makeBar(ist("2026-12-22T10:00"), 100);
    expect(applyQuote(last, null, quoteAt("2026-12-22T09:59", 90, 10), "1m")).toBeNull();
  });
});

describe("ChartModel", () => {
  const time = ist("2026-12-22T10:00");

  it("does not count volume from a price that was there before the bars", () => {
    const model = new ChartModel("TCS", "5m", [makeBar(time, 100, { volume: 50 })]);
    model.start(quoteAt("2026-12-22T10:01", 101, 100));
    model.apply(quoteAt("2026-12-22T10:02", 102, 5000));
    expect(model.bars.at(-1)).toMatchObject({ close: 102, volume: 50 });
    model.apply(quoteAt("2026-12-22T10:03", 103, 5025));
    expect(model.bars.at(-1)).toMatchObject({ close: 103, volume: 75 });
  });

  it("leaves the loaded bars alone, because the query cache owns them", () => {
    const loaded = [makeBar(time, 100)];
    new ChartModel("TCS", "5m", loaded).apply(quoteAt("2026-12-22T10:02", 120, 10));
    expect(loaded).toEqual([makeBar(time, 100)]);
  });

  it("keeps live bars that a reload does not have yet, and counts on from them", () => {
    const loaded = [makeBar(time, 100)];
    const first = new ChartModel("TCS", "5m", loaded);
    first.apply(quoteAt("2026-12-22T10:02", 100, 10));
    first.apply(quoteAt("2026-12-22T10:06", 101, 30));
    const second = new ChartModel("TCS", "5m", loaded, first);
    second.apply(quoteAt("2026-12-22T10:07", 102, 35));
    expect(second.bars).toHaveLength(2);
    expect(second.bars.at(-1)).toMatchObject({ close: 102, volume: 25 });
  });

  it("takes nothing over from another symbol", () => {
    const other = new ChartModel("INFY", "5m", [makeBar(time + 300, 7)]);
    expect(new ChartModel("TCS", "5m", [makeBar(time, 100)], other).bars).toHaveLength(1);
    expect(other.apply(quoteAt("2026-12-22T10:06", 101, 30))).toBe(false);
  });
});

it("keepNewerBars prefers what was loaded", () => {
  const merged = keepNewerBars([makeBar(1, 10), makeBar(2, 20)], [makeBar(2, 99), makeBar(3, 30)]);
  expect(merged.map((bar) => bar.close)).toEqual([10, 20, 30]);
});
