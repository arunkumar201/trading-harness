import { describe, expect, it } from "vitest";

import { researchAnswer, researchRuns } from "../../http/analyst-shapes";
import { alertNotifications, serverAlerts } from "../../http/tool-shapes";
import type { HarnessApi } from "../../client";
import type { ResearchPlan } from "../../types";
import { SampleMarket } from "../market/market";
import { testApi, testClock } from "../testing";
import { SampleResearch } from "./research";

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

  it("offers every researcher on a plan, and runs only the ticked ones", async () => {
    const { now } = testClock();
    const market = new SampleMarket({ seed: 7, now, tickMs: 1000 });
    const research = new SampleResearch(market, null, now);
    const { plan } = research.plan({ symbol: "TCS" }).data as { plan: ResearchPlan };
    const names = plan.steps.map(({ name }) => name);
    const listed = async (researchers: string[]) => {
      const run = research.start({ symbol: "TCS", researchers }).data as { run_id: string };
      return (await research.follow(run.run_id).next()).value;
    };
    expect(await listed(names)).toMatchObject({ steps: [...names, "review"] });
    expect(await listed(["news"])).toMatchObject({ steps: ["price", "news", "risk", "review"] });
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
