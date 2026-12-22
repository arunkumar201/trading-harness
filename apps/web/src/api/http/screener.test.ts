import { describe, expect, it } from "vitest";

import { isAbort } from "../client";
import { dailyBars, fakeBackend, json, META, notFound, symbolOf } from "./fake-backend";
import { createHttpApi } from "./index";

const instruments = (count: number) =>
  Array.from({ length: count }, (_, i) => ({
    symbol: `S${i}`,
    name: `Stock ${i}`,
    sector: "IT",
    exchange: "NSE",
    isin: null,
  }));

function setup(count: number, bars: (symbol: string) => Response | "hang") {
  const load = { now: 0, most: 0 };
  const backend = fakeBackend(async ({ path }) => {
    if (path.endsWith("/screener")) return notFound();
    if (path.endsWith("/instruments")) return json({ instruments: instruments(count), meta: META });
    load.now += 1;
    load.most = Math.max(load.most, load.now);
    await Promise.resolve();
    load.now -= 1;
    return bars(symbolOf(path));
  });
  return { ...backend, load, api: createHttpApi({ fetch: backend.fetch }) };
}

const closes = Array.from({ length: 60 }, (_, i) => 100 + i);

describe("getScreener", () => {
  it("uses the backend's own screener when there is one", async () => {
    const { fetch, calls } = fakeBackend(() => json({ rows: [], meta: META }));
    expect(await createHttpApi({ fetch }).getScreener()).toEqual({ rows: [], meta: META });
    expect(calls).toHaveLength(1);
  });

  it("builds rows from daily bars, six at a time, and remembers the 404", async () => {
    const { api, load, paths } = setup(20, (symbol) => json(dailyBars(symbol, closes)));
    const { rows, meta } = await api.getScreener();
    expect(rows).toHaveLength(20);
    expect(rows[0]).toMatchObject({
      symbol: "S0",
      last: 159,
      rsi_14: 100,
      sma_50: 134.5,
      high_52w: 161,
      low_52w: 98,
    });
    expect(rows[0]?.change_pct).toBeCloseTo((1 / 158) * 100);
    expect(meta.issues).toEqual([]);
    expect(load.most).toBeLessThanOrEqual(6);
    await api.getScreener();
    expect(paths().filter((path) => path.endsWith("/screener"))).toHaveLength(1);
  });

  it("leaves out symbols that fail or are too new, and says so", async () => {
    const { api } = setup(3, (symbol) => {
      if (symbol === "S0") return json({}, 500);
      return json(dailyBars(symbol, symbol === "S1" ? [5] : closes));
    });
    const { rows, meta } = await api.getScreener();
    expect(rows.map(({ symbol }) => symbol)).toEqual(["S2"]);
    expect(meta.issues).toEqual(["No usable price history for S0, S1."]);
  });

  it("stops at 250 symbols and says so", async () => {
    const { api, calls } = setup(260, (symbol) => json(dailyBars(symbol, [1, 2])));
    const { rows, meta } = await api.getScreener();
    expect(rows).toHaveLength(250);
    expect(calls).toHaveLength(252);
    expect(meta.issues).toEqual(["Only the first 250 of 260 symbols are shown."]);
  });

  it("fails when every symbol fails, and at once without a sign-in", async () => {
    const down = setup(8, () => json({}, 500));
    await expect(down.api.getScreener()).rejects.toMatchObject({ code: "server_error" });
    const out = setup(100, () => json({}, 401));
    await expect(out.api.getScreener()).rejects.toMatchObject({ code: "unauthorized" });
    expect(out.calls.length).toBeLessThan(20);
  });

  it("stops asking when it is aborted", async () => {
    const { api, calls } = setup(50, () => "hang");
    const controller = new AbortController();
    const result = api.getScreener({ signal: controller.signal });
    await new Promise((resolve) => setTimeout(resolve, 5));
    controller.abort();
    await expect(result).rejects.toSatisfy(isAbort);
    expect(calls).toHaveLength(8);
  });
});
