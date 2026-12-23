import { describe, expect, it } from "vitest";

import { alertNotifications, serverAlerts } from "../../http/tool-shapes";
import type { HarnessApi } from "../../client";
import { testApi, testClock } from "../testing";

const read = async (api: HarnessApi) => ({
  alerts: serverAlerts((await api.runTool("list_alerts", {})).data, "data").alerts,
  inbox: alertNotifications((await api.runTool("list_notifications", {})).data, "data"),
});

describe("sample alerts", () => {
  it("refuses a tool it does not have", async () => {
    await expect(testApi().runTool("nothing", {})).rejects.toMatchObject({ status: 404 });
  });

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
