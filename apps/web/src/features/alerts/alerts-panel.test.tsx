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
import { AlertsPanel, AlertWatcher, useUnreadAlerts } from "./index";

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
  expect(await screen.findByText(/These alerts are checked on the server/)).toBeVisible();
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

it("lists stale feed, daily loss and forecast alerts", async () => {
  const alert = {
    status: "active",
    created_at: "2026-12-22T05:30:00Z",
    repeat: "every",
    expires_at: null,
  };
  const stale = { kind: "stale_feed", seconds: 90 };
  const loss = { kind: "daily_loss", pct_of_limit: "80" };
  const forecast = { kind: "forecast_change", points: "10", horizon_sessions: 5 };
  const alerts = [
    { ...alert, id: "a1", name: "Feed", instrument_id: "NSE:TCS", trigger: stale },
    { ...alert, id: "a2", name: "Loss", instrument_id: null, trigger: loss },
    { ...alert, id: "a3", name: "Model", instrument_id: "NSE:TCS", trigger: forecast },
  ];
  const runTool: HarnessApi["runTool"] = async (name, args) => {
    const answer = await inbox()(name, args);
    return name === "list_alerts" ? { ...answer, data: { alerts } } : answer;
  };
  setup({ runTool });
  const list = await screen.findByRole("list", { name: "Alerts" });
  const [feed, account, model] = within(list).getAllByRole("listitem");
  expect(feed).toHaveTextContent("TCS No price for over 90 s");
  expect(account).toHaveTextContent("Account Today's loss reaches 80.00% of the daily limit");
  expect(model).toHaveTextContent(
    "TCS Forecast chance of a rise over 5 sessions changes by 10 points",
  );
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

it("leads from a message to its stock", async () => {
  usePreferences.setState({ symbol: "TCS" });
  const { user } = setup({ runTool: inbox("ITC is up") });
  await user.click(await screen.findByRole("button", { name: "Show ITC" }));
  expect(usePreferences.getState().symbol).toBe("ITC");
});

it("sets, pauses and deletes an alert on an indicator", async () => {
  let alerts: Record<string, unknown>[] = [];
  const runTool = vi.fn<HarnessApi["runTool"]>(async (name, args) => {
    if (name === "create_alert") {
      const made = { id: "a1", status: "active", created_at: "2026-12-22T05:30:00Z" };
      alerts = [{ ...made, repeat: "once", expires_at: null, ...args }];
    }
    if (name === "set_alert_enabled") alerts = alerts.map((it) => ({ ...it, status: "paused" }));
    if (name === "delete_alert") alerts = [];
    const answer = await inbox()(name, args);
    return name === "list_alerts" ? { ...answer, data: { alerts } } : answer;
  });
  const { user } = setup({ runTool });
  await user.selectOptions(await screen.findByRole("combobox", { name: "When TCS" }), "RSI above");
  const level = screen.getByRole("textbox", { name: "RSI level" });
  const bars = screen.getByRole("textbox", { name: "Bars" });
  expect(level).toHaveValue("70");
  await user.clear(bars);
  await user.type(bars, "1{Enter}");
  expect(bars).toHaveAccessibleDescription("Enter a number of bars from 2 to 400.");
  expect(level).not.toBeInvalid();
  await user.clear(bars);
  await user.type(bars, "14");
  await user.clear(level);
  await user.type(level, "100{Enter}");
  expect(level).toBeInvalid();
  await user.clear(level);
  await user.type(level, "65");
  await user.selectOptions(screen.getByRole("combobox", { name: "Length of a bar" }), "15 minutes");
  await user.click(screen.getByRole("button", { name: "Add alert" }));
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "TCS, RSI(14) on 15m bars is above 65.00",
    instrument_id: "NSE:TCS",
    trigger: {
      kind: "indicator",
      indicator: "rsi",
      side: "above",
      period: 14,
      level: 65,
      interval: "15m",
    },
    fire_if_already_true: false,
  });
  const list = await screen.findByRole("list", { name: "Alerts" });
  expect(list).toHaveTextContent("TCS RSI(14) on 15m bars is above 65.00Waiting");
  await user.click(screen.getByRole("button", { name: /^Pause: TCS/ }));
  await waitFor(() => expect(list).toHaveTextContent("Paused"));
  await user.click(screen.getByRole("button", { name: /^Delete: TCS/ }));
  expect(await screen.findByText(/No alerts yet/)).toBeVisible();
});

it("sets an alert on a jump in volume and on an average", async () => {
  const runTool = vi.fn(inbox());
  const { user } = setup({ runTool });
  const when = await screen.findByRole("combobox", { name: "When TCS" });
  await user.selectOptions(when, "Volume jumps");
  const times = screen.getByRole("textbox", { name: "Times average" });
  await user.clear(times);
  await user.type(times, "1{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("more than 1 and up to 1000");
  await user.clear(times);
  await user.type(times, "2.5{Enter}");
  expect(runTool).toHaveBeenCalledWith(
    "create_alert",
    expect.objectContaining({ trigger: { kind: "volume_jump", multiple: 2.5, interval: "5m" } }),
  );
  await user.selectOptions(when, "Closes below its average (EMA)");
  expect(screen.getAllByRole("textbox")).toHaveLength(1);
  await user.click(screen.getByRole("button", { name: "Add alert" }));
  expect(runTool).toHaveBeenCalledWith(
    "create_alert",
    expect.objectContaining({
      trigger: expect.objectContaining({
        indicator: "ema",
        side: "below",
        period: 20,
        level: null,
      }),
    }),
  );
});

/** What the condition list offers under these services, for this stock. */
const chooser = async (changed: Partial<ServicesData["services"][number]> = {}) => {
  const runTool = vi.fn(inbox());
  const { user } = setup({
    runTool,
    getServices: async () => ({
      ...services(true),
      services: services(true).services.map((service) =>
        service.name === "news" ? { ...service, ...changed } : service,
      ),
    }),
  });
  const when = await screen.findByRole("combobox", { name: /^When / });
  return { user, runTool, when, add: () => screen.getByRole("button", { name: "Add alert" }) };
};

it("sets an alert on news about a stock, with or without words", async () => {
  const { user, runTool, when, add } = await chooser();
  await user.selectOptions(when, "News about this stock");
  await user.click(add());
  const news = { kind: "event", kinds: [], tags: [], min_severity: 0, verified_only: false };
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "TCS, News",
    instrument_id: "NSE:TCS",
    trigger: { ...news, keywords: [] },
  });
  const words = screen.getByRole("textbox", { name: "Words in the headline" });
  await user.type(words, "merger, , big order,merger{Enter}");
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "TCS, News about merger, big order",
    instrument_id: "NSE:TCS",
    trigger: { ...news, keywords: ["merger", "big order"] },
  });
});

it("needs a word for news about any stock", async () => {
  const { user, runTool, when, add } = await chooser();
  await user.selectOptions(when, "News about any stock");
  await user.click(add());
  expect(screen.getByRole("alert")).toHaveTextContent("Enter at least one word");
  const words = screen.getByRole("textbox", { name: "Words in the headline" });
  await user.type(words, `${"x".repeat(81)}{Enter}`);
  expect(screen.getByRole("alert")).toHaveTextContent("up to 80 characters");
  expect(runTool).not.toHaveBeenCalledWith("create_alert", expect.anything());
  await user.clear(words);
  await user.type(words, "merger{Enter}");
  expect(runTool).toHaveBeenCalledWith(
    "create_alert",
    expect.objectContaining({ name: "Any stock, News about merger", instrument_id: null }),
  );
});

it("says why there are no news alerts without a news service", async () => {
  const detail = "World news isn't connected yet.";
  const { user, runTool, when, add } = await chooser({ health: "not_configured", detail });
  for (const label of ["News about this stock", "News about any stock"]) {
    await user.selectOptions(when, label);
    expect(add()).toBeDisabled();
    expect(add()).toHaveAccessibleDescription(`News alerts aren't available. ${detail}`);
  }
  await user.type(screen.getByRole("textbox", { name: "Words in the headline" }), "x{Enter}");
  expect(runTool).not.toHaveBeenCalledWith("create_alert", expect.anything());
  await user.selectOptions(when, "Today's loss reaches");
  expect(add()).toBeEnabled();
});

it("sets an alert on a changed forecast and on the day's loss", async () => {
  const { user, runTool, when } = await chooser();
  await user.selectOptions(when, "Forecast for 20 sessions moves by");
  const points = screen.getByRole("textbox", { name: "Points" });
  expect(points).toHaveValue("10");
  await user.clear(points);
  await user.type(points, "101{Enter}");
  expect(screen.getByRole("alert")).toHaveTextContent("above 0, up to 100");
  await user.clear(points);
  await user.type(points, "7.5{Enter}");
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "TCS, Forecast chance of a rise over 20 sessions changes by 7.5 points",
    instrument_id: "NSE:TCS",
    trigger: { kind: "forecast_change", points: 7.5, horizon_sessions: 20 },
  });

  await user.selectOptions(when, "Today's loss reaches");
  expect(screen.getByText(/whole paper account, not only TCS/)).toBeVisible();
  const share = screen.getByRole("textbox", { name: "% of loss limit" });
  expect(share).toHaveValue("80");
  await user.clear(share);
  await user.type(share, "0{Enter}");
  expect(share).toBeInvalid();
  await user.clear(share);
  await user.type(share, "50{Enter}");
  expect(runTool).toHaveBeenCalledWith("create_alert", {
    name: "Account, Today's loss reaches 50.00% of the daily limit",
    instrument_id: null,
    trigger: { kind: "daily_loss", pct_of_limit: 50 },
  });
});

it("offers no forecast and no stock news alerts on a BSE listing", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  const { user, when, add } = await chooser();
  for (const label of ["News about this stock", "Forecast for 5 sessions moves by"]) {
    await user.selectOptions(when, label);
    expect(add()).toBeDisabled();
    expect(add()).toHaveAccessibleDescription(/for NSE listings only/);
  }
  await user.selectOptions(when, "News about any stock");
  expect(add()).toBeEnabled();
});

const Count = () => <output>{String(useUnreadAlerts())}</output>;

it("counts unread messages for the tab, and none while this browser keeps the alerts", async () => {
  const server = renderPanel(<Count />, { getServices, runTool: inbox("a", "b") });
  await waitFor(() => expect(server.container).toHaveTextContent("2"));
  server.unmount();
  const runTool = vi.fn(inbox("a"));
  const own = renderPanel(<Count />, { getServices: async () => services(false), runTool });
  await waitFor(() => expect(own.container).toHaveTextContent("null"));
  expect(runTool).not.toHaveBeenCalled();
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
  // The sample can check only prices, so it offers nothing else.
  expect(screen.queryByRole("option", { name: "RSI above" })).toBeNull();
  await user.type(level, "1{Enter}");
  clock.forward(2000);
  await waitFor(() => expect(screen.getByText(/Triggered and ended/)).toBeVisible(), {
    timeout: 7000,
  });
  const messages = screen.getByRole("list", { name: "Messages" });
  expect(messages).toHaveTextContent(/\[SAMPLE\] TCS is at ₹/);
  expect(within(messages).getByText("Sample")).toBeVisible();
}, 10_000);
