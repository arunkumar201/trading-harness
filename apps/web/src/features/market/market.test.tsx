import { act, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { IndexLevel, MarketOverview, MarketRegime } from "@/api/types";
import { makeAccount, renderPanel, SAMPLE_META } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { MarketStrip, MoversPanel } from "./index";

const mover = (symbol: string, change_pct: number) => ({
  symbol,
  name: `${symbol} Limited`,
  close: 100,
  change_pct,
  spark: [],
});
const overview: MarketOverview = {
  meta: SAMPLE_META,
  breadth: { advances: 31, declines: 17, unchanged: 2 },
  sectors: [
    { sector: "IT", change_pct: -0.4, members: 4 },
    { sector: "Banks", change_pct: 1.2, members: 6 },
  ],
  movers: { gainers: [mover("TCS", 3.1)], losers: [mover("INFY", -2.4)] },
  index: {
    name: "Equal-weight universe",
    points: [
      { date: "2026-12-21", value: 1000 },
      { date: "2026-12-22", value: 995 },
    ],
  },
};
const regime: MarketRegime = {
  state: "bearish",
  index: "Index",
  trend_pct: -3.1,
  volatility_pct: 0.84,
  usual_volatility_pct: 0.79,
  volatility_ratio: 1.06,
  sessions: 272,
  members: 50,
  meta: SAMPLE_META,
};
const level: IndexLevel = {
  symbol: "INDEX:SAMPLE",
  name: "Sample Market Index",
  date: "2026-12-22",
  level: 1234.5,
  change: -6.2,
  change_pct: -0.5,
  source: "Average price of the sample stocks",
  synthetic: true,
};
const backend = {
  getIndices: async () => ({ indices: [] }),
  getOverview: async () => overview,
  getRegime: async () => regime,
} satisfies Partial<HarnessApi>;

const strip = () => screen.getByRole("region", { name: "Market summary" });

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("shows the regime, the index and the breadth in one row, with their day", async () => {
  renderPanel(<MarketStrip />, backend);
  expect(await within(strip()).findByText("Bearish")).toBeVisible();
  expect(strip()).toHaveTextContent("Trend-3.10%");
  expect(strip()).toHaveTextContent("Volatility0.84%");
  expect(strip()).toHaveTextContent("Universe index-0.50%");
  expect(strip()).toHaveTextContent("Advances31");
  expect(strip()).toHaveTextContent("Declines17");
  expect(strip()).toHaveTextContent("Best: Banks+1.20%");
  expect(strip()).toHaveTextContent("Close of 22 Dec 2026");
  expect(within(strip()).getByText("Sample")).toBeVisible();
});

it("leaves the sample badge to the account strip while the account is a sample too", async () => {
  renderPanel(<MarketStrip />, { ...backend, getAccount: async () => makeAccount() });
  expect(await within(strip()).findByText("Bearish")).toBeVisible();
  await act(async () => {});
  expect(within(strip()).queryByText("Sample")).toBeNull();
});

it("shows a dash with the reason where there is too little history", async () => {
  renderPanel(<MarketStrip />, {
    getOverview: async () => ({ ...overview, index: { name: "Index", points: [] } }),
    getRegime: async () => ({
      ...regime,
      state: "unknown",
      trend_pct: null,
      volatility_pct: null,
      sessions: 40,
    }),
  });
  expect(await within(strip()).findByText(/Not known yet/)).toHaveTextContent(
    "(40 sessions, too few)",
  );
  expect(strip()).toHaveTextContent("Universe index– Needs two sessions of prices.");
});

it("shows the index with its change and its own sample mark, and opens its chart", async () => {
  const { user } = renderPanel(<MarketStrip />, {
    ...backend,
    getIndices: async () => ({ indices: [level] }),
    getAccount: async () => makeAccount(), // the strip above says "Sample" for the rest
  });
  const index = await within(strip()).findByRole("button", { name: /Sample Market Index/ });
  expect(index).toHaveTextContent("Sample Market Index1,234.50-0.50%Sample");
  await user.click(index);
  expect(usePreferences.getState().symbol).toBe("INDEX:SAMPLE");
});

it("says that there is no index data, and shows no zero for it", async () => {
  renderPanel(<MarketStrip />, backend);
  expect(await within(strip()).findByText("No index data")).toBeVisible();
  expect(strip()).not.toHaveTextContent(/0\.00/);
});

it("shows a dash for the change of an index with one level", async () => {
  const first = { ...level, change: null, change_pct: null };
  renderPanel(<MarketStrip />, { ...backend, getIndices: async () => ({ indices: [first] }) });
  expect(await within(strip()).findByRole("button")).toHaveTextContent("1,234.50–");
});

it("says which index the market mood is about", async () => {
  renderPanel(<MarketStrip />, {
    ...backend,
    getRegime: async () => ({ ...regime, index: "Equal-weight universe" }),
  });
  expect(await within(strip()).findByText("by Equal-weight universe")).toBeInTheDocument();
});

it("says which part didn't load and offers to try again", async () => {
  const getRegime = vi
    .fn<HarnessApi["getRegime"]>()
    .mockRejectedValueOnce(new Error("down"))
    .mockResolvedValue(regime);
  const { user } = renderPanel(<MarketStrip />, { ...backend, getRegime });
  expect(await within(strip()).findByRole("alert")).toHaveTextContent("Market regime didn't load.");
  await user.click(within(strip()).getByRole("button", { name: "Try again" }));
  expect(await within(strip()).findByText("Bearish")).toBeVisible();
});

it("counts the market again each minute, beside prices that move", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let advances = 3;
  renderPanel(<MarketStrip />, {
    getOverview: async () => ({ ...overview, breadth: { advances, declines: 1, unchanged: 0 } }),
  });
  expect(await screen.findByText("3")).toBeVisible();
  advances = 7;
  await act(() => vi.advanceTimersByTimeAsync(61_000));
  expect(await screen.findByText("7")).toBeVisible();
  vi.useRealTimers();
});

it("opens a mover on the chart, and ranks the sectors", async () => {
  const { user } = renderPanel(<MoversPanel />, backend);
  const losers = await screen.findByRole("region", { name: "Losers" });
  await user.click(within(losers).getByRole("button", { name: /INFY NSE.*-2\.40%/ }));
  expect(usePreferences.getState().symbol).toBe("INFY");
  await user.click(screen.getByRole("radio", { name: "Sectors" }));
  const sectors = within(screen.getByRole("list", { name: "Sectors" })).getAllByRole("listitem");
  expect(sectors.map((row) => row.textContent)).toEqual([
    "Show the stocks of Banks+1.20%",
    "Show the stocks of IT-0.40%",
  ]);
});

it("lists the stocks of a sector in the screener", async () => {
  usePreferences.setState({ leftTab: "watchlist" });
  const { user } = renderPanel(<MoversPanel />, { getOverview: async () => overview });
  await user.click(await screen.findByRole("radio", { name: "Sectors" }));
  await user.click(await screen.findByRole("button", { name: /Show the stocks of IT/ }));
  expect(usePreferences.getState().leftTab).toBe("screener");
  await vi.waitFor(() =>
    expect(new URLSearchParams(window.location.search).get("screen_sector")).toBe("IT"),
  );
});
