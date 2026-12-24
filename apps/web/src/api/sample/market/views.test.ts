import { expect, it } from "vitest";

import { rsi, sma } from "@/lib/indicators";
import { exchangeOf } from "@/lib/instrument";

import { isAbort } from "../../client";
import { testApi } from "../testing";

it("works out the screener from the same bars the chart shows", async () => {
  const api = testApi();
  const { rows } = await api.getScreener();
  const row = rows.find(({ symbol }) => symbol === "SBIN");
  const { bars } = await api.getBars("SBIN", "1d");
  const closes = bars.map((bar) => bar.close);
  const year = bars.slice(-252);
  expect(row?.last).toBe(closes.at(-1));
  expect(row?.change_pct).toBeCloseTo(((closes.at(-1) ?? 0) / (closes.at(-2) ?? 1) - 1) * 100, 8);
  expect(row?.sma_50).toBeCloseTo(sma(closes, 50).at(-1) ?? 0, 8);
  expect(row?.rsi_14).toBeCloseTo(rsi(closes, 14).at(-1) ?? 0, 3);
  expect(row?.high_52w).toBe(Math.max(...year.map((bar) => bar.high)));
  expect(row?.low_52w).toBe(Math.min(...year.map((bar) => bar.low)));
  const usual = bars.slice(-21, -1).reduce((sum, bar) => sum + bar.volume, 0) / 20;
  expect(row?.volume_ratio).toBeCloseTo((row?.volume ?? 0) / usual, 8);
});

it("makes up a delivery share and flows, the same all day, under the mark of a sample", async () => {
  const api = testApi();
  const { rows, flows, meta } = await api.getScreener();
  expect(meta.synthetic).toBe(true);
  const shares = rows.map(({ delivery_pct }) => delivery_pct ?? 0);
  expect(Math.min(...shares)).toBeGreaterThanOrEqual(20);
  expect(Math.max(...shares)).toBeLessThanOrEqual(80);
  expect(new Set(shares).size).toBeGreaterThan(10);
  expect(flows).not.toBeNull();
  expect((await testApi().getScreener()).flows).toEqual(flows);
});

it("sums up the market from the same quotes, each company once", async () => {
  const api = testApi();
  const overview = await api.getOverview();
  const all = (await api.getScreener()).rows;
  const rows = all.filter(({ symbol }) => exchangeOf(symbol) === "NSE");
  expect(all).toHaveLength(2 * rows.length);
  expect(overview.index.name).toBe(`Sample ${rows.length} index`);
  const { advances, declines, unchanged } = overview.breadth;
  expect(advances).toBe(rows.filter((row) => row.change_pct > 0).length);
  expect(advances + declines + unchanged).toBe(rows.length);
  expect(overview.sectors.reduce((sum, { members }) => sum + members, 0)).toBe(rows.length);
  const best = Math.max(...rows.map((row) => row.change_pct));
  expect(overview.movers.gainers[0]?.change_pct ?? 0).toBeCloseTo(Math.max(best, 0), 8);
  expect(overview.movers.losers.every((mover) => mover.change_pct < 0)).toBe(true);
  expect(overview.index.points.at(-1)?.date).toBe("2026-12-22");
  const dates = overview.index.points.map(({ date }) => date);
  expect(dates).toEqual([...new Set(dates)].sort());
});

it("marks every event as a sample, newest first, none in the future", async () => {
  const { events, meta } = await testApi().getEvents(50);
  expect(events).toHaveLength(15);
  expect(meta).toMatchObject({ health: "ok", source: "Sample events" });
  expect(events.every(({ title, url }) => title.startsWith("Sample:") && url === null)).toBe(true);
  const times = events.map(({ occurred_at }) => occurred_at ?? "");
  expect(times).toEqual([...times].sort().toReversed());
  expect((times[0] ?? "") < "2026-12-22T05:30:20").toBe(true);
  expect((await testApi().getEvents(3)).events).toHaveLength(3);
});

it("says why a sample event bears on a stock, and filters by that", async () => {
  const api = testApi();
  const { instruments } = await api.listInstruments();
  const known = new Set(instruments.map(({ symbol }) => symbol));
  const linked = (await api.getEvents(50)).events.flatMap(({ impacts }) => impacts);
  expect(linked).not.toHaveLength(0);
  expect(linked.every(({ symbol, reason }) => known.has(symbol) && reason)).toBe(true);
  const [oil, ...others] = (await api.getEvents(50, { symbols: ["ONGC", "WIPRO"] })).events;
  expect(others).toEqual([]);
  expect(oil?.title).toContain("Crude oil");
  expect(oil?.impacts.map(({ symbol }) => symbol)).toEqual(["ONGC"]);
  const metals = await api.getEvents(50, { sector: "Metals & Mining", category: "news" });
  expect(metals.events.map(({ title }) => title)).toEqual([expect.stringContaining("Steel")]);
  expect((await api.getEvents(50, { severity: "high", category: "cyber" })).events).toHaveLength(1);
});

it("reports its services and that nothing trades live", async () => {
  const { services, chat, live_trading } = await testApi().getServices();
  expect(services.map(({ name }) => name)).toEqual([
    "market",
    "research",
    "analyst",
    "paper",
    "news",
    "forecasts",
    "monitoring",
  ]);
  expect(chat).toEqual({ mode: "commands", model: null });
  expect(live_trading).toBe(false);
});

it("stops when asked, before or during a call", async () => {
  const before = AbortSignal.abort();
  await expect(testApi().getOverview({ signal: before })).rejects.toSatisfy(isAbort);
  const during = new AbortController();
  const call = testApi({ latencyMs: 10_000 }).getBars("TCS", "1d", { signal: during.signal });
  during.abort();
  await expect(call).rejects.toSatisfy(isAbort);
});

it("refuses a symbol it does not have", async () => {
  await expect(testApi().getBars("NOPE", "1d")).rejects.toMatchObject({ code: "unknown_symbol" });
});
