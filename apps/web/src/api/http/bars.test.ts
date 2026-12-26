import { describe, expect, it } from "vitest";

import type { Bar } from "../types";
import { toWeekly } from "./bars";
import { dailyBars, fakeBackend, json, META } from "./fake-backend";
import { createHttpApi } from "./index";

const day = (date: string) => Date.parse(date) / 1000;
const setup = (route: Parameters<typeof fakeBackend>[0]) => {
  const backend = fakeBackend(route);
  return { ...backend, api: createHttpApi({ fetch: backend.fetch }) };
};
const failing = (code: string) =>
  setup(() => json({ error: { code, message: "No such thing." } }, 404)).api;
const prices = { open: 1, high: 3, low: 1, close: 2, volume: 10 };

const bar = (date: string, values: Partial<Bar>): Bar => ({
  ...prices,
  time: day(date),
  ...values,
});

const intraday = (time: string, interval = "5m") =>
  json({ symbol: "TCS", interval, bars: [{ time, ...prices }], meta: META });

describe("daily bars", () => {
  it("asks for 1100 days and puts them in order, once each", async () => {
    const series = dailyBars("M&M", [10, 11, 12]);
    const { api, paths } = setup(() =>
      json({ ...series, bars: series.bars.toReversed().concat(series.bars) }),
    );
    const { bars, timeframe } = await api.getBars("M&M", "1d");
    expect(paths()).toEqual(["/api/v1/market/bars/M%26M?days=1100&backup=true"]);
    expect(timeframe).toBe("1d");
    expect(bars.map(({ time, close }) => [time, close])).toEqual([
      [day("2026-12-19"), 10],
      [day("2026-12-20"), 11],
      [day("2026-12-21"), 12],
    ]);
  });

  it("keeps the exchange in the address, and knows an NSE stock by either name", async () => {
    const asked = setup(() => json(dailyBars("BSE:M&M", [10])));
    expect((await asked.api.getBars("BSE:M&M", "1d")).symbol).toBe("BSE:M&M");
    expect(asked.paths()).toEqual(["/api/v1/market/bars/BSE%3AM%26M?days=1100&backup=true"]);
    const prefixed = setup(() => json(dailyBars("NSE:TCS", [10])));
    expect((await prefixed.api.getBars("TCS", "1d")).bars).toHaveLength(1);
    // The same company on the other exchange is another stock.
    await expect(prefixed.api.getBars("BSE:TCS", "1d")).rejects.toThrow();
  });

  it("refuses another stock's bars and a broken date", async () => {
    const wrong = setup(() => json(dailyBars("INFY", [1, 2])));
    await expect(wrong.api.getBars("TCS", "1d")).rejects.toMatchObject({ code: "bad_response" });
    const bars = [{ date: "2026-13-45", ...prices }];
    const broken = setup(() => json({ symbol: "TCS", bars, meta: META }));
    await expect(broken.api.getBars("TCS", "1d")).rejects.toThrow(/bars\[0\]\.date/);
  });
});

describe("weekly bars", () => {
  it("joins days into weeks that start on Monday, across a new year", () => {
    const weeks = toWeekly([
      bar("2026-12-31", { open: 5, high: 9, low: 4, close: 6 }),
      bar("2027-01-01", { open: 6, high: 7, low: 2, close: 3 }),
      bar("2027-01-03", { open: 3, high: 12, low: 3, close: 8 }),
      bar("2027-01-04", { open: 8, close: 9 }),
    ]);
    expect(weeks).toEqual([
      { time: day("2026-12-28"), open: 5, high: 12, low: 2, close: 8, volume: 30 },
      { time: day("2027-01-04"), open: 8, high: 3, low: 1, close: 9, volume: 10 },
    ]);
    expect(toWeekly([])).toEqual([]);
  });

  it("are built from daily bars", async () => {
    const { api, paths } = setup(() =>
      json(
        dailyBars(
          "TCS",
          Array.from({ length: 14 }, () => 5),
        ),
      ),
    );
    const series = await api.getBars("TCS", "1w");
    expect(series.timeframe).toBe("1w");
    expect(series.bars.every(({ time }) => new Date(time * 1000).getUTCDay() === 1)).toBe(true);
    expect(paths()).toEqual(["/api/v1/market/bars/TCS?days=1100&backup=true"]);
  });
});

describe("intraday bars", () => {
  it("are used when the backend says which interval it sent", async () => {
    const { api, paths } = setup(() => intraday("2026-12-21T09:15:00+05:30"));
    const { bars, timeframe } = await api.getBars("TCS", "5m");
    expect(paths()[0]).toMatch(/interval=5m$/);
    expect(timeframe).toBe("5m");
    expect(bars[0]?.time).toBe(Date.parse("2026-12-21T03:45:00Z") / 1000);
  });

  it("are refused when the backend ignored the interval, and not asked for again", async () => {
    const { api, calls } = setup(() => json(dailyBars("TCS", [1, 2, 3])));
    await expect(api.getBars("TCS", "5m")).rejects.toMatchObject({ code: "unsupported_timeframe" });
    // A 4xx status, because the app tries anything else twice more and the person waits for it.
    await expect(api.getBars("TCS", "1h")).rejects.toMatchObject({
      code: "unsupported_timeframe",
      status: 404,
    });
    expect(calls).toHaveLength(1);
    expect((await api.getBars("TCS", "1d")).bars).toHaveLength(3);
  });

  it("are refused when there is no live feed, but an unknown stock is its own error", async () => {
    await expect(failing("not_found").getBars("TCS", "5m")).rejects.toMatchObject({
      code: "unsupported_timeframe",
    });
    await expect(failing("unknown_symbol").getBars("TCS", "5m")).rejects.toMatchObject({
      code: "unknown_symbol",
    });
  });

  it("are refused for a US share without asking, because it has daily prices only", async () => {
    const { fetch, paths } = fakeBackend(() => json({}));
    await expect(createHttpApi({ fetch }).getBars("NYSE:HARBYLUX", "5m")).rejects.toMatchObject({
      code: "unsupported_timeframe",
    });
    expect(paths()).toEqual([]);
  });

  it("are refused for a different interval or a time with no offset", async () => {
    const other = setup(() => intraday("2026-12-21T09:15:00Z", "1d"));
    await expect(other.api.getBars("TCS", "5m")).rejects.toMatchObject({
      code: "unsupported_timeframe",
    });
    const local = setup(() => intraday("2026-12-21T09:15:00"));
    await expect(local.api.getBars("TCS", "5m")).rejects.toMatchObject({ code: "bad_response" });
  });
});
