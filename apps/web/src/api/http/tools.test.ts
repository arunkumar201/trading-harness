import { expect, it } from "vitest";

import { fakeBackend, json, notFound } from "./fake-backend";
import { createHttpApi } from "./index";
import { alertNotifications, serverAlerts } from "./tool-shapes";

/** As Python writes it: a Decimal is text, and every default is filled in. */
const ALERT = {
  id: "5f0c",
  status: "active",
  created_at: "2026-12-22T05:30:00Z",
  name: "TCS level",
  instrument_id: "NSE:TCS",
  trigger: { kind: "price_level", side: "above", level: "3300.50", rearm_pct: "0.1" },
  severity: "info",
  channels: ["in_app"],
  repeat: "once",
  cooldown_seconds: 0,
  fire_if_already_true: true,
  expires_at: null,
};
const withTrigger = (trigger: object) => ({ alerts: [{ ...ALERT, trigger }] });

const read = (trigger: object) => () => serverAlerts(withTrigger(trigger), "data");

it("runs a tool by its name and keeps the answer", async () => {
  const answer = {
    summary: "1 alert.",
    data: { alerts: [ALERT] },
    source: "harness-monitoring",
    as_of: "2026-12-22T05:30:00Z",
    synthetic: false,
  };
  const { fetch, calls } = fakeBackend(() => json(answer));
  expect(await createHttpApi({ fetch }).runTool("list_alerts", { limit: 5 })).toEqual(answer);
  expect(calls[0]).toMatchObject({
    method: "POST",
    path: "/api/v1/tools/list_alerts",
    body: { arguments: { limit: 5 } },
  });
});

it("says when the backend has no such tool, and passes on why a tool refused", async () => {
  const missing = createHttpApi({ fetch: fakeBackend(notFound).fetch });
  await expect(missing.runTool("list_alerts", {})).rejects.toMatchObject({ status: 404 });
  const refusal = json({ error: { code: "tool_error", message: "No alert 5f0c." } }, 400);
  const refusing = createHttpApi({ fetch: fakeBackend(() => refusal).fetch });
  await expect(refusing.runTool("delete_alert", {})).rejects.toMatchObject({
    code: "tool_error",
    message: "No alert 5f0c.",
  });
});

it.each([
  [
    { kind: "percent_move", direction: "either", pct: "2.5", window_seconds: 300 },
    { kind: "percent_move", direction: "either", pct: 2.5, window_seconds: 300 },
  ],
  [
    { kind: "volume_jump", multiple: 3, interval: "5m", lookback_bars: 20, min_bars: 5 },
    { kind: "volume_jump", multiple: 3, interval: "5m" },
  ],
  [
    { kind: "indicator", indicator: "ema", side: "below", period: 20, level: null, interval: "1h" },
    { kind: "indicator", indicator: "ema", side: "below", period: 20, level: null, interval: "1h" },
  ],
  [
    { kind: "price_level", side: "crossing_up", level: "3300.50", rearm_pct: "0.1" },
    { kind: "price_level", side: "crossing_up", level: 3300.5 },
  ],
  [
    {
      kind: "indicator",
      indicator: "sma",
      side: "crossing",
      period: 20,
      slow_period: 50,
      level: null,
      interval: "5m",
    },
    {
      kind: "indicator",
      indicator: "sma",
      side: "crossing",
      period: 20,
      slow_period: 50,
      level: null,
      interval: "5m",
    },
  ],
  [
    { kind: "event", kinds: [], tags: ["rbi"], keywords: [], min_severity: 0, verified_only: true },
    { kind: "event", kinds: [], tags: ["rbi"], keywords: [], min_severity: 0, verified_only: true },
  ],
  [
    { kind: "stale_feed", seconds: 60 },
    { kind: "stale_feed", seconds: 60 },
  ],
  [
    { kind: "daily_loss", pct_of_limit: "80" },
    { kind: "daily_loss", pct_of_limit: 80 },
  ],
  [
    { kind: "forecast_change", points: "10" },
    { kind: "forecast_change", points: 10 },
  ],
])("reads the trigger %o", (sent, expected) => {
  expect(serverAlerts(withTrigger(sent), "data").alerts[0]?.trigger).toEqual(expected);
});

it("reads levels that are text and names the field that changed", () => {
  expect(serverAlerts({ alerts: [ALERT] }, "data").alerts[0]?.trigger).toEqual({
    kind: "price_level",
    side: "above",
    level: 3300.5,
  });
  expect(read({ kind: "price_level", side: "above", level: "" })).toThrow(
    "data.alerts[0].trigger.level",
  );
  expect(read({ kind: "moon_phase" })).toThrow("data.alerts[0].trigger.kind");
  expect(() => alertNotifications({ notifications: [] }, "data")).toThrow("data.unread");
});
