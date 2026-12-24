import { focusManager } from "@tanstack/react-query";
import { act, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { DailySource, DataMeta, EventsData, MarketOverview, ServicesData } from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { DataStatusPanel } from "./index";

const REAL: DataMeta = { ...SAMPLE_META, source: "NSE bhavcopy", synthetic: false };
const overview = (meta: DataMeta): MarketOverview => ({
  meta,
  breadth: { advances: 0, declines: 0, unchanged: 0 },
  sectors: [],
  movers: { gainers: [], losers: [] },
  index: { name: "Index", points: [] },
});
const news = (meta: Partial<EventsData["meta"]> = {}): EventsData => ({
  events: [],
  meta: {
    source: "WorldMonitor",
    as_of: "2026-12-22T05:00:00Z",
    health: "ok",
    detail: "",
    ...meta,
  },
});
const BAR = { time: 1, open: 1, high: 1, low: 1, close: 1, volume: 1 };
const NSE: DailySource = {
  source: "nse",
  synthetic: false,
  last_complete_session: "2026-12-21",
  expected_session: "2026-12-22",
  late: true,
  gap_count: 2,
  gaps: [
    { day: "2026-12-22", status: "missing", detail: "The file is not there." },
    { day: "2026-12-18", status: "waiting", detail: null },
  ],
  rows: 2000,
  rejected_rows: 1,
  problem: null,
};
const backend = (extra: Partial<HarnessApi> = {}): Partial<HarnessApi> => ({
  kind: "api",
  getOverview: async () => overview(REAL),
  getBars: async (symbol, timeframe) => ({
    symbol,
    timeframe,
    bars: [BAR],
    meta: { ...REAL, adjusted: false, issues: ["2 x missing session"] },
  }),
  getServices: async () => services,
  getDailySources: async () => [NSE],
  getEvents: async () => news({ health: "down", detail: "It stopped answering at 10:00." }),
  ...extra,
});
const services: ServicesData = {
  services: [
    { name: "market", title: "Market data", health: "ok", detail: "40 stocks.", tools: [] },
    {
      name: "news",
      title: "WorldMonitor",
      health: "not_configured",
      detail: "An admin can turn it on.",
      tools: [],
      setup: "WORLDMONITOR_URL connects it.",
    },
  ],
  chat: { mode: "commands", model: null },
  live_trading: false,
};
const part = (title: RegExp | string) => {
  const item = screen.getByRole("heading", { name: title }).closest("li");
  if (!item) throw new Error("Not in a list");
  return item;
};

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("says where each kind of data comes from, how old it is and what is wrong", async () => {
  const { feed } = renderPanel(<DataStatusPanel />, backend());
  act(() => feed.status.setState({ state: "delayed", detail: "Last close.", meta: REAL }));
  await screen.findByText("2 x missing session");
  expect(part("Live prices")).toHaveTextContent(/Prices delayed.*NSE bhavcopy.*Last close\./);
  expect(part("Daily prices")).toHaveTextContent(
    /Up to 22 Dec 2026.*NSE bhavcopy.*Adjusted for splits/,
  );
  expect(part("Price history of RELIANCE")).toHaveTextContent(/Not adjusted.*2 x missing session/);
  expect(part("News and events")).toHaveTextContent(
    /Not answering.*WorldMonitor.*Updated 22 Dec, 10:30.*It stopped answering/,
  );
  expect(screen.queryByText("Sample data")).toBeNull();
});

it("says which days the collected prices miss", async () => {
  renderPanel(<DataStatusPanel />, backend());
  expect(await screen.findByText("2 days have no prices.")).toBeVisible();
  expect(part("Collected prices, NSE")).toHaveTextContent(
    /Late, up to 21 Dec 2026.*2,000 stocks.*1 row was refused.*22 Dec 2026: The file is not there\..*18 Dec 2026: Not collected yet/,
  );
  expect(part("Collected prices, NSE")).not.toHaveTextContent("Sample data");
});

it("says when nothing is collected yet, and when a year has no holiday list", async () => {
  const none = {
    ...NSE,
    last_complete_session: null,
    late: false,
    gap_count: 0,
    gaps: [],
    rows: 0,
  };
  renderPanel(
    <DataStatusPanel />,
    backend({ getDailySources: async () => [{ ...none, problem: "No holiday list for 2027." }] }),
  );
  expect(await screen.findByText("No holiday list for 2027.")).toBeVisible();
  expect(part("Collected prices, NSE")).toHaveTextContent("None yet");
});

it("keeps the collected prices on screen when asking again fails", async () => {
  let fails = false;
  renderPanel(
    <DataStatusPanel />,
    backend({
      getDailySources: async () => {
        if (fails) throw new ApiError("internal", "It broke.", 500);
        return [NSE];
      },
    }),
  );
  expect(await screen.findByText("2 days have no prices.")).toBeVisible();
  fails = true;
  act(() => focusManager.setFocused(false));
  act(() => focusManager.setFocused(true));
  expect(await screen.findByText(/Last refresh failed\. It broke\./)).toBeVisible();
  expect(screen.getByText("2 days have no prices.")).toBeVisible();
  act(() => focusManager.setFocused(undefined));
});

it("connects to live prices also when no other panel is open", async () => {
  renderPanel(
    <DataStatusPanel />,
    backend({
      streamQuotes: (_symbols, { onState }) => {
        onState("live");
        return () => {};
      },
    }),
  );
  await waitFor(() => expect(part("Live prices")).toHaveTextContent("Prices live"));
});

it("marks made-up data, and follows the stock that is open", async () => {
  renderPanel(<DataStatusPanel />, backend({ getOverview: async () => overview(SAMPLE_META) }));
  await waitFor(() => expect(part("Daily prices")).toHaveTextContent("Sample data"));
  act(() => usePreferences.getState().setSymbol("BSE:TCS"));
  expect(part("Price history of TCS BSE")).not.toHaveTextContent("Sample data");
});

it("keeps the other sources when one fails, and asks that one again", async () => {
  let fails = true;
  const { user } = renderPanel(
    <DataStatusPanel />,
    backend({
      getOverview: async () => {
        if (fails) throw new ApiError("unavailable", "No prices are loaded.");
        return overview(REAL);
      },
    }),
  );
  expect(part("Daily prices")).toHaveTextContent("Loading");
  await waitFor(() => expect(part("Daily prices")).toHaveTextContent("No prices are loaded."));
  await waitFor(() => expect(part("News and events")).toHaveTextContent("WorldMonitor"));
  expect(screen.getAllByRole("alert")).toHaveLength(1);
  fails = false;
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(part("Daily prices")).toHaveTextContent("NSE bhavcopy"));
});

it("says when a stock has no prices", async () => {
  renderPanel(
    <DataStatusPanel />,
    backend({
      getBars: async (symbol, timeframe) => ({ symbol, timeframe, bars: [], meta: REAL }),
    }),
  );
  expect(await screen.findByText("It has no prices.")).toBeVisible();
});

const row = (name: string) => screen.getByRole("row", { name: new RegExp(`^${name}`) });

it("lists every service in its own words, with the chat and real orders", async () => {
  renderPanel(<DataStatusPanel />, backend());
  await screen.findByRole("table", { name: "Services and how each one is" });
  expect(row("Market data")).toHaveTextContent(/Working.*40 stocks\./);
  expect(row("Market data")).not.toHaveTextContent("Setup");
  expect(row("WorldMonitor")).toHaveTextContent(
    /Not connected.*An admin can turn it on\..*Setup: WORLDMONITOR_URL connects it\./,
  );
  expect(row("Chat")).toHaveTextContent("Commands only");
  expect(row("Real orders")).toHaveTextContent(/Off.*Paper money only/);
});
