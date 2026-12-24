import { expect, it } from "vitest";

import { analysisEvents, liveAnalysis } from "../../http/analysis-shapes";
import { testApi } from "../testing";

it("reads every sample stock in the shape of the service, and marks it as made up", async () => {
  const api = testApi();
  const { instruments } = await api.listInstruments();
  const readings = await Promise.all(
    instruments.map(async ({ symbol }) => {
      const answer = await api.runTool("get_live_analysis", { symbol });
      expect(answer.synthetic).toBe(true);
      return liveAnalysis(answer.data, "data").analysis;
    }),
  );
  for (const { synthetic, price, technicals } of readings) {
    expect(synthetic).toBe(true);
    if (!technicals) throw new Error("Every sample stock has years of prices");
    const { score, signal, trend, support, resistance, checklist } = technicals;
    expect(score).toBeGreaterThanOrEqual(0);
    expect(score).toBeLessThanOrEqual(100);
    // As in the service, the trend holds a good score back.
    if (signal === "buy" || signal === "strong_buy") expect(trend).toMatch(/up$/);
    for (const level of support) expect(level).toBeLessThanOrEqual(price + 0.01);
    for (const level of resistance) expect(level).toBeGreaterThan(price);
    // Volume and VWAP are not worked out here, so they are not known and not a pass.
    expect(checklist.filter(({ passed }) => passed === null)).toHaveLength(2);
  }
  expect(new Set(readings.map(({ technicals }) => technicals?.trend)).size).toBeGreaterThan(2);
});

it("refuses a stock it doesn't have, and makes up no changes", async () => {
  const api = testApi();
  await expect(api.runTool("get_live_analysis", { symbol: "NSE:NOPE" })).rejects.toThrow(/NOPE/);
  const { data } = await api.runTool("get_analysis_events", { symbol: "NSE:TCS" });
  expect(analysisEvents(data, "data").events).toEqual([]);
});
