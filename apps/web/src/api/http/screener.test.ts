import { describe, expect, it } from "vitest";

import type { ScreenerRow } from "../types";
import { fakeBackend, json, META, notFound } from "./fake-backend";
import { createHttpApi } from "./index";

const row: ScreenerRow = {
  symbol: "TCS",
  name: "TCS",
  sector: "IT",
  last: 159,
  change_pct: 0.6,
  volume: 1000,
  volume_ratio: 1.8,
  delivery_pct: 61.2,
  rsi_14: 55.1,
  sma_50: null,
  high_52w: 161,
  low_52w: 98,
};

const flows = { fii_net_cr: -1200.5, dii_net_cr: 900 };

function setup(reply: () => Response) {
  const { fetch, paths } = fakeBackend(reply);
  return { api: createHttpApi({ fetch }), paths };
}

describe("getScreener", () => {
  it("takes every row from one request", async () => {
    const { api, paths } = setup(() => json({ rows: [row], total: 1, flows, meta: META }));
    expect(await api.getScreener()).toEqual({ rows: [row], flows, meta: META });
    expect(paths()).toEqual(["/api/v1/market/screener?limit=5000"]);
  });

  it("says so when the backend has more stocks than it sent", async () => {
    const { api } = setup(() => json({ rows: [row], total: 6000, flows: null, meta: META }));
    const { flows: none, meta } = await api.getScreener();
    expect(none).toBeNull();
    expect(meta.issues).toEqual(["Only the first 1 of 6000 stocks are shown."]);
  });

  it("fails without the route, and never builds the list from bars", async () => {
    const { api, paths } = setup(notFound);
    await expect(api.getScreener()).rejects.toMatchObject({ code: "not_found" });
    expect(paths()).toHaveLength(1);
  });
});
