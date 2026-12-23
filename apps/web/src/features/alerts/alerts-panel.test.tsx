import { act, screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { SAMPLE_SERVICES } from "@/api/sample/services";
import { testApi, testClock } from "@/api/sample/testing";
import type { ServicesData } from "@/api/types";
import { makeQuote, renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { useAlerts } from "./alert-store";
import { AlertsPanel, AlertWatcher } from "./index";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS" });
  useAlerts.setState({ alerts: [], notify: false });
});
afterEach(() => void vi.useRealTimers());

const App = () => (
  <>
    <AlertWatcher />
    <AlertsPanel />
    <Toaster />
  </>
);

const services = (hasAlerts: boolean): ServicesData => ({
  ...SAMPLE_SERVICES,
  services: SAMPLE_SERVICES.services.filter(({ name }) => hasAlerts || name !== "monitoring"),
});

const getServices = async () => services(true);

const setup = (methods: Partial<HarnessApi> = {}) =>
  renderPanel(<App />, { kind: "api", getServices, runTool: testApi().runTool, ...methods });

/** Answers as the real service would, with this inbox. */
const inbox =
  (...titles: string[]): HarnessApi["runTool"] =>
  async (name) => ({
    summary: "",
    data:
      name === "list_alerts"
        ? { alerts: [] }
        : {
            unread: titles.length,
            notifications: titles
              .map((title, i) => ({
                seq: i + 1,
                id: `n${i + 1}`,
                kind: "alert",
                title,
                body: "Reported by <b>Wire</b>.\nAlert: News",
                severity: "warning",
                instrument_id: "NSE:ITC",
                ref_id: null,
                is_sample: false,
                created_at: "2026-12-22T05:30:00Z",
                read_at: null,
              }))
              .toReversed(),
          },
    source: "harness-monitoring",
    as_of: null,
    synthetic: false,
  });

it("keeps alerts in this browser when the backend can't", async () => {
  setup({ getServices: async () => services(false) });
  expect(await screen.findByText(/kept in this browser and checked only while/)).toBeVisible();
});

it("doesn't guess where alerts are when the backend doesn't answer", async () => {
  setup({ getServices: () => Promise.reject(new ApiError("unreachable", "No answer.")) });
  expect(await screen.findByRole("alert")).toHaveTextContent("No answer.");
  expect(screen.queryByText(/kept in this browser/)).toBeNull();
});

it("sets, pauses, resumes and deletes an alert on the backend", async () => {
  const runTool = vi.fn(testApi().runTool);
  const { user, tick } = setup({ runTool });
  expect(await screen.findByText(/The backend keeps and checks these alerts/)).toBeVisible();
  const level = screen.getByRole("textbox", { name: "Price, ₹" });
  tick(makeQuote("TCS", 100));
  await user.clear(level);
  await user.type(level, "90{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("already true: the price is ₹100.00 now");

  await user.clear(level);
  await user.type(level, "99,999.5{Enter}");
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "TCS, Price at or above ₹99,999.50",
    instrument_id: "NSE:TCS",
    trigger: { kind: "price_level", side: "above", level: 99999.5 },
  });
  const list = await screen.findByRole("list", { name: "Alerts" });
  const row = () => within(list).getByRole("listitem");
  expect(row()).toHaveTextContent(/^TCS Price at or above ₹99,999\.50Waiting$/);
  await user.click(screen.getByRole("button", { name: /^Pause: TCS/ }));
  await user.click(await screen.findByRole("button", { name: /^Resume: TCS/ }));
  await screen.findByRole("button", { name: /^Pause: TCS/ });
  await user.click(screen.getByRole("button", { name: /^Delete: TCS/ }));
  expect(await screen.findByText(/No alerts yet/)).toBeVisible();
  expect(useAlerts.getState().alerts).toEqual([]);
});

it("lists stale feed and daily loss alerts", async () => {
  const alert = {
    status: "active",
    created_at: "2026-12-22T05:30:00Z",
    repeat: "every",
    expires_at: null,
  };
  const stale = { kind: "stale_feed", seconds: 90 };
  const loss = { kind: "daily_loss", pct_of_limit: "80" };
  const alerts = [
    { ...alert, id: "a1", name: "Feed", instrument_id: "NSE:TCS", trigger: stale },
    { ...alert, id: "a2", name: "Loss", instrument_id: null, trigger: loss },
  ];
  const runTool: HarnessApi["runTool"] = async (name, args) => {
    const answer = await inbox()(name, args);
    return name === "list_alerts" ? { ...answer, data: { alerts } } : answer;
  };
  setup({ runTool });
  const list = await screen.findByRole("list", { name: "Alerts" });
  const [feed, account] = within(list).getAllByRole("listitem");
  expect(feed).toHaveTextContent("TCS No price for over 90 s");
  expect(account).toHaveTextContent("Account Today's loss reaches 80.00% of the daily limit");
});

it("says when only sample prices triggered an alert", async () => {
  const alert = {
    id: "a1",
    status: "active",
    created_at: "2026-12-22T05:30:00Z",
    fired_on_sample: true,
    name: "x",
    instrument_id: "NSE:TCS",
    trigger: { kind: "price_level", side: "above", level: "90", rearm_pct: "0.1" },
    repeat: "once",
    expires_at: null,
  };
  const runTool: HarnessApi["runTool"] = async (name, args) => {
    const answer = await inbox()(name, args);
    return name === "list_alerts" ? { ...answer, data: { alerts: [alert] } } : answer;
  };
  setup({ runTool });
  const list = await screen.findByRole("list", { name: "Alerts" });
  expect(list).toHaveTextContent("Triggered on sample prices, still waiting for real ones");
});

it("sets a percent move, and shows why the backend refused", async () => {
  const { runTool: run } = testApi();
  const runTool = vi.fn<HarnessApi["runTool"]>((name, args) =>
    name === "create_alert"
      ? Promise.reject(new ApiError("tool_error", "There are already 200 active alerts.", 400))
      : run(name, args),
  );
  const { user } = setup({ runTool });
  await user.selectOptions(await screen.findByRole("combobox"), "Moves down in a day by");
  const size = screen.getByRole("textbox", { name: "Change, %" });
  expect(size).toHaveValue("2.00");
  await user.clear(size);
  await user.type(size, "-3{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("above 0, up to 100");
  await user.clear(size);
  await user.type(size, "3{Enter}");
  expect(runTool).toHaveBeenCalledWith(
    "create_alert",
    expect.objectContaining({ trigger: { kind: "percent_move", direction: "down", pct: 3 } }),
  );
  expect(await screen.findByText("There are already 200 active alerts.")).toBeVisible();
});

it("shows outside text as text and marks messages as read", async () => {
  const evil = `<img src=x onerror=alert(1)> [link](https://example.com)`;
  const runTool = vi.fn(inbox("ITC is up", evil));
  const { user, container } = setup({ runTool });
  const messages = await screen.findByRole("list", { name: "Messages" });
  expect(within(messages).getByText(evil, { exact: false })).toBeVisible();
  expect(container.querySelector("img, a, b")).toBeNull();
  expect(screen.getByText("2 unread")).toBeVisible();
  // They were there before the page opened, so they are not news.
  expect(document.querySelector("[data-sonner-toast]")).toBeNull();
  await user.click(screen.getByRole("button", { name: "Mark as read: ITC is up" }));
  expect(runTool).toHaveBeenCalledWith("mark_notifications_read", { notification_ids: ["n1"] });
  await user.click(screen.getByRole("button", { name: "Mark all as read" }));
  expect(runTool).toHaveBeenCalledWith("mark_notifications_read", {
    notification_ids: ["n2", "n1"],
  });
});

const wait = () => act(() => vi.advanceTimersByTimeAsync(5_100));

it("says so when an alert triggers, whichever panel is open", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let answer = inbox();
  renderPanel(
    <>
      <AlertWatcher />
      <Toaster />
    </>,
    { kind: "api", getServices, runTool: (name, args) => answer(name, args) },
  );
  await wait();
  answer = inbox("ITC is at ₹500.00");
  await wait();
  expect(await screen.findByText("ITC is at ₹500.00")).toBeInTheDocument();
  answer = inbox("ITC is at ₹500.00", "b", "c", "d", "e");
  await wait();
  expect(await screen.findByText("4 new alert messages")).toBeInTheDocument();
  expect(screen.queryByText("e")).toBeNull();
});

it("keeps showing alerts that were set in this browser before", async () => {
  useAlerts.setState({
    alerts: [{ id: "a", symbol: "ITC", condition: "price_above", level: 100, triggered: null }],
  });
  const { user } = setup();
  await screen.findByText("Still in this browser");
  await user.click(screen.getByRole("button", { name: /^Delete: ITC/ }));
  expect(screen.queryByText("Still in this browser")).toBeNull();
});

it("works in sample mode, labelled as such", async () => {
  const clock = testClock();
  const { runTool } = testApi({ now: clock.now });
  const { user } = setup({ kind: "sample", runTool });
  expect(await screen.findByText(/These alerts watch simulated prices/)).toBeVisible();
  const level = screen.getByRole("textbox", { name: "Price, ₹" });
  await user.type(level, "1{Enter}");
  clock.forward(2000);
  await waitFor(() => expect(screen.getByText(/Triggered and ended/)).toBeVisible(), {
    timeout: 7000,
  });
  const messages = screen.getByRole("list", { name: "Messages" });
  expect(messages).toHaveTextContent(/\[SAMPLE\] TCS is at ₹/);
  expect(within(messages).getByText("Sample")).toBeVisible();
}, 10_000);
