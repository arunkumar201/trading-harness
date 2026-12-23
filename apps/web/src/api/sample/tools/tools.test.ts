import { describe, expect, it } from "vitest";

import { researchAnswer, researchRuns } from "../../http/analyst-shapes";
import {
  alertNotifications,
  serverAlerts,
  stockForecasts,
  stockRankings,
} from "../../http/tool-shapes";
import type { HarnessApi } from "../../client";
import { testApi, testClock } from "../testing";

/** Every field of packages/prediction's Forecast, plus the one its tools add. */
const FORECAST_FIELDS = [
  "as_of_session",
  "created_at",
  "daily_volatility",
  "data_fingerprint",
  "data_kind",
  "expected_return",
  "forecast_id",
  "instrument_id",
  "is_backfill",
  "median_turnover",
  "model_id",
  "model_status",
  "net_expected_return",
  "prob_loss",
  "prob_positive",
  "prob_target",
  "reference_close",
  "regime",
  "round_trip_cost",
  "schema_version",
  "spec",
];

const rank = async (api: HarnessApi, args: object) => {
  const result = await api.runTool("get_stock_rankings", args);
  return { ...result, data: stockRankings(result.data, "data") };
};
const ALL = { horizon: 5, allow_experimental: true };

describe("sample predictions", () => {
  it("has the fields of the real service and gives the same answer every time", async () => {
    const result = await testApi().runTool("get_stock_forecast", { instrument_id: "NSE:TCS" });
    const { forecasts } = result.data as { forecasts: object[] };
    expect(forecasts).toHaveLength(2);
    for (const item of forecasts) expect(Object.keys(item).sort()).toEqual(FORECAST_FIELDS);
    expect(stockForecasts(result.data, "data").forecasts[0]).toMatchObject({
      as_of_session: "2026-12-21",
      model_status: "experimental",
      data_kind: "sample",
    });
    expect(result.synthetic).toBe(true);
    expect(await testApi().runTool("get_stock_forecast", { instrument_id: "NSE:TCS" })).toEqual(
      result,
    );
  });

  it("ranks nothing until experimental models are allowed", async () => {
    const off = await rank(testApi(), { horizon: 5 });
    expect(off.data).toMatchObject({ bullish: [], bearish: [] });
    expect(off.data.rejected).toEqual({ model_not_approved: off.data.considered });

    const on = await rank(testApi(), ALL);
    const { bullish, bearish, rejected, considered } = on.data;
    expect(on.summary).toMatch(/^SAMPLE DATA: .* EXPERIMENTAL MODEL: /);
    expect(bullish.length).toBeGreaterThan(0);
    expect(bearish.length).toBeGreaterThan(0);
    for (const { forecast } of bullish) expect(forecast.net_expected_return).toBeGreaterThan(0);
    for (const { forecast } of bearish) expect(forecast.expected_return).toBeLessThan(0);
    const scores = bullish.map(({ score }) => score);
    expect(scores).toEqual([...scores].sort((a, b) => b - a));
    const left = Object.values(rejected).reduce((sum, n) => sum + n, 0);
    expect(left + bullish.length + bearish.length).toBeLessThanOrEqual(considered);
  });

  it("refuses what the service would refuse", async () => {
    const api = testApi();
    await expect(api.runTool("get_stock_rankings", { horizon: 7 })).rejects.toMatchObject({
      code: "tool_error",
    });
    await expect(api.runTool("get_stock_forecast", { instrument_id: "NSE:NOPE" })).rejects.toThrow(
      /NSE:NOPE/,
    );
    await expect(api.runTool("nothing", {})).rejects.toMatchObject({ status: 404 });
  });
});

const read = async (api: HarnessApi) => ({
  alerts: serverAlerts((await api.runTool("list_alerts", {})).data, "data").alerts,
  inbox: alertNotifications((await api.runTool("list_notifications", {})).data, "data"),
});

describe("sample alerts", () => {
  it("fires once when the price is there, and marks it as a sample", async () => {
    const clock = testClock();
    const api = testApi({ now: clock.now });
    const add = (level: number, side: "above" | "below") =>
      api.runTool("create_alert", {
        name: `TCS ${side}`,
        instrument_id: "NSE:TCS",
        trigger: { kind: "price_level", side, level },
      });
    await add(1, "above");
    await add(1, "below");
    clock.forward(2000);
    const { alerts, inbox } = await read(api);
    expect(alerts.map(({ name, status }) => [name, status])).toEqual([
      ["TCS below", "active"],
      ["TCS above", "done"],
    ]);
    expect(inbox).toMatchObject({ unread: 1, notifications: [{ is_sample: true, read_at: null }] });
    expect(inbox.notifications[0]?.title).toMatch(
      /^\[SAMPLE\] TCS is at ₹[\d,.]+, at or above ₹1\.00$/,
    );

    clock.forward(2000);
    expect((await read(api)).inbox.notifications).toHaveLength(1);
    await api.runTool("mark_notifications_read", {
      notification_ids: [inbox.notifications[0]?.id],
    });
    expect((await read(api)).inbox.unread).toBe(0);
  });

  it("pauses, resumes, deletes and keeps them for the next visit", async () => {
    const api = testApi({ storage: localStorage });
    await api.runTool("create_alert", {
      name: "Move",
      instrument_id: "NSE:ITC",
      trigger: { kind: "percent_move", direction: "either", pct: 90 },
    });
    const alert_id = (await read(api)).alerts[0]?.id;
    await api.runTool("set_alert_enabled", { alert_id, enabled: false });
    const later = testApi({ storage: localStorage });
    expect((await read(later)).alerts[0]).toMatchObject({ status: "paused", id: alert_id });
    await later.runTool("set_alert_enabled", { alert_id, enabled: true });
    expect((await read(later)).alerts[0]?.status).toBe("active");
    await later.runTool("delete_alert", { alert_id });
    expect((await read(later)).alerts).toEqual([]);
    await expect(later.runTool("delete_alert", { alert_id })).rejects.toThrow(/No alert/);
  });
});

const readReport = async (api: HarnessApi, run_id: string) =>
  researchAnswer((await api.runTool("get_research_report", { run_id })).data, "data");
const readRuns = async (api: HarnessApi) =>
  researchRuns((await api.runTool("list_research_runs", { limit: 50 })).data, "data").runs;

describe("sample research", () => {
  it("goes from waiting to a report whose claims all have a source, and keeps the run", async () => {
    const clock = testClock();
    const api = testApi({ now: clock.now, storage: localStorage });
    await api.runTool("start_research", { symbol: "TCS", question: "Is it dear?" });
    const [{ run_id, status } = { run_id: "", status: "" }] = await readRuns(api);
    expect(status).toBe("queued");
    clock.forward(2000);
    expect(await readReport(api, run_id)).toEqual({ run_id, status: "running", report: null });
    clock.forward(5000);
    const done = (await readReport(testApi({ now: clock.now, storage: localStorage }), run_id))
      .report;
    expect(done).toMatchObject({ symbol: "TCS", question: "Is it dear?", synthetic: true });
    const ids = done?.sources.map(({ id }) => id);
    for (const { sources } of done?.claims ?? []) {
      expect(sources.length).toBeGreaterThan(0);
      expect(ids).toEqual(expect.arrayContaining(sources));
    }
    // Too late to stop it.
    await api.runTool("cancel_research", { run_id });
    expect((await readRuns(api))[0]?.status).toBe("done");
  });

  it("stops a run, and refuses a stock or a run that it doesn't know", async () => {
    const api = testApi();
    await api.runTool("start_research", { symbol: "TCS" });
    const run_id = (await readRuns(api))[0]?.run_id ?? "";
    await api.runTool("cancel_research", { run_id });
    expect((await readReport(api, run_id)).status).toBe("cancelled");
    await expect(api.runTool("start_research", { symbol: "NOPE" })).rejects.toThrow(/NOPE/);
    await expect(api.runTool("get_research_report", { run_id: "x" })).rejects.toThrow(
      /no research/,
    );
  });
});
