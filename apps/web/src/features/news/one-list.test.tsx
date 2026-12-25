import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { EventFilter, EventLink, EventsData, WorldEvent } from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const headline = (id: string, occurred_at: string): WorldEvent => ({
  id,
  title: `Title ${id}`,
  category: "news",
  severity: "low",
  country: null,
  source: "Test Wire",
  url: null,
  occurred_at,
  available_at: occurred_at,
  linked_stocks: 0,
  impacts: [],
});
const link = (stocks: string[], stocks_total = stocks.length): EventLink => ({
  basis: "rule",
  rule_ids: [stocks.join()],
  what: "crude oil up",
  reason: "retailers buy crude",
  direction: -1,
  strength: "high",
  source: null,
  stocks,
  stocks_total,
  stocks_without_prices: [],
});
const crude: WorldEvent = {
  ...headline("crude", "2026-12-21T05:00:00Z"),
  linked_stocks: 2,
  impacts: ["IOC", "TCS"].map((symbol) => ({
    symbol,
    direction: "down",
    strength: "high",
    reason: "Retailers buy crude",
    source_url: null,
  })),
};
const quiet = headline("quiet", "2026-12-22T05:00:00Z");

const events =
  (meta: Partial<EventsData["meta"]> = {}, list = [crude, quiet]) =>
  // Narrows by stock as the backend does.
  async (_limit: number, { symbols }: EventFilter = {}) => ({
    events: list.filter(
      ({ impacts }) => !symbols || impacts.some(({ symbol }) => symbols.includes(symbol)),
    ),
    meta: { source: "WorldMonitor", as_of: null, health: "ok" as const, detail: "", ...meta },
  });
const impactsOf =
  (...links: EventLink[]): HarnessApi["getImpacts"] =>
  async (ticker) => ({
    events: [{ ...crude, links: links.filter((l) => !ticker || l.stocks.includes(ticker)) }].filter(
      (event) => event.links.length,
    ),
    note: "By hand.",
    meta: {
      source: "WorldMonitor",
      as_of: null,
      synthetic: false,
      stocks_synthetic: false,
      detail: "1 of 2.",
    },
  });
const filings: HarnessApi["getAnnouncementFeed"] = async (symbols) => ({
  announcements: (symbols ?? ["RELIANCE", "TCS"]).map((symbol) => ({
    symbol,
    date: "2026-12-21",
    category: "Dividend",
    subject: `Words of ${symbol}`,
    attachment: null,
  })),
  more: false,
  meta: {
    source: "NSE file",
    as_of: "2026-12-22",
    synthetic: false,
    rejected: 0,
    issues: [],
    loaded: true,
  },
});

const backend = (extra: Partial<HarnessApi> = {}): Partial<HarnessApi> => ({
  kind: "api",
  getEvents: events(),
  getImpacts: impactsOf(link(["IOC"]), link(["TCS"])),
  getAnnouncementFeed: filings,
  ...extra,
});
const titles = () => screen.getAllByText(/^(Title|Words)/).map(({ textContent }) => textContent);
const row = (text: string) => screen.getByText(text).closest("li") as HTMLElement;
const pick = async (user: ReturnType<typeof renderPanel>["user"], option: string) => {
  await user.click(screen.getByRole("combobox", { name: "Stocks" }));
  await user.click(await screen.findByRole("option", { name: option }));
};

const sampleImpacts: HarnessApi["getImpacts"] = async (ticker, options) => {
  const answer = await impactsOf(link(["IOC"]))(ticker, options);
  return { ...answer, meta: { ...answer.meta, synthetic: true } };
};

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useNewsSettings.setState({ stocks: "all" });
  usePreferences.setState(
    { ...usePreferences.getInitialState(), symbol: "RELIANCE", watchlist: ["TCS", "BSE:TCS"] },
    true,
  );
});

it("puts headlines, impacts and announcements in one list, by day and newest first", async () => {
  renderPanel(<NewsPanel />, backend());
  await screen.findByText("Words of TCS");
  // The linked headline shows once, as an impact, and every company is asked for at once.
  expect(titles()).toEqual(["Title quiet", "Words of RELIANCE", "Words of TCS", "Title crude"]);
  const days = screen.getAllByRole("heading", { level: 3 }).map(({ textContent }) => textContent);
  expect(days).toEqual(["22 Dec 2026", "21 Dec 2026"]);
  expect(row("Title quiet")).toHaveTextContent(/^Headline/);
  expect(row("Words of TCS")).toHaveTextContent(/^Announcement/);
  expect(row("Title crude")).toHaveTextContent(/^Impact.*Rule, not a forecast/);
  expect(screen.queryByText(/^Sample/)).toBeNull();
});

it("narrows the list to the watchlist and to the stock on the chart", async () => {
  const { user } = renderPanel(<NewsPanel />, backend());
  await screen.findByText("Words of TCS");
  await pick(user, "Watchlist");
  await waitFor(() => expect(titles()).toEqual(["Words of TCS", "Title crude"]));
  const links = within(screen.getByRole("list", { name: "Links" })).getAllByRole("listitem");
  expect(links).toHaveLength(1);
  expect(links[0]).toHaveTextContent("TCS");
  await pick(user, "Only RELIANCE");
  await waitFor(() => expect(titles()).toEqual(["Words of RELIANCE"]));
});

it("keeps a rule about the whole market for the watchlist", async () => {
  window.history.replaceState(null, "", "/?news=impacts&news_stocks=watchlist");
  renderPanel(<NewsPanel />, backend({ getImpacts: impactsOf(link(["IOC"], 40)) }));
  expect(await screen.findByText("and 39 more")).toBeVisible();
});

it("opens on announcements and sample impacts when world news is not connected", async () => {
  const { user } = renderPanel(
    <NewsPanel />,
    backend({
      getEvents: events({ health: "not_configured", detail: "Off." }, []),
      getImpacts: sampleImpacts,
    }),
  );
  expect(await screen.findByText("World news is not connected.")).toBeVisible();
  expect(await screen.findByText("Words of TCS")).toBeVisible();
  // The announcements are real and the headline is not, so the mark is on the row.
  await screen.findByText("Title crude");
  expect(within(row("Title crude")).getByText("Sample headlines")).toBeVisible();
  expect(screen.getAllByText(/^Sample/)).toHaveLength(1);

  await user.click(screen.getByRole("radio", { name: "Headlines" }));
  await user.click(screen.getByRole("button", { name: "Show announcements" }));
  expect(screen.getByRole("radio", { name: "Announcements" })).toBeChecked();
});

it("keeps the rest when one source fails, and asks only that one again", async () => {
  const getImpacts = vi
    .fn(impactsOf(link(["IOC"])))
    .mockRejectedValueOnce(new ApiError("tool_error", "The news service is down.", 400));
  const { user } = renderPanel(<NewsPanel />, backend({ getImpacts }));
  expect(await screen.findByText("Words of TCS")).toBeVisible();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "Stock impacts did not load. The news service is down.",
  );
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  expect(screen.getByText("Rule, not a forecast")).toBeVisible();
});

it("selects a stock for the whole workspace", async () => {
  const { user } = renderPanel(<NewsPanel />, backend());
  await user.click(await screen.findByRole("button", { name: /^IOC/ }));
  expect(usePreferences.getState().symbol).toBe("IOC");
});

it("narrows all three kinds to a sector", async () => {
  const { user } = renderPanel(
    <NewsPanel />,
    backend({
      listInstruments: async () => ({
        instruments: [
          { symbol: "TCS", name: "TCS", sector: "IT", exchange: "NSE", isin: null },
          { symbol: "IOC", name: "IOC", sector: "Energy", exchange: "NSE", isin: null },
        ],
        meta: SAMPLE_META,
      }),
      getEvents: async (_limit, { sector } = {}) =>
        events({}, sector ? [crude] : [crude, quiet])(1),
    }),
  );
  await screen.findByText("Words of TCS");
  await pick(user, "Energy");
  await waitFor(() => expect(titles()).toEqual(["Words of IOC", "Title crude"]));
  const links = within(screen.getByRole("list", { name: "Links" })).getAllByRole("listitem");
  expect(links).toHaveLength(1);
  expect(links[0]).toHaveTextContent("IOC");
  expect(window.location.search).toContain("news_stocks=sector:Energy");
});

it("shows the stocks of a headline that the list of impacts leaves out", async () => {
  renderPanel(<NewsPanel />, backend({ getImpacts: impactsOf() }));
  const list = await screen.findByRole("list", { name: "Linked stocks: Title crude" });
  expect(list).toHaveTextContent("Negative, strong link. Retailers buy crude");
  expect(screen.getByText("Links to stocks are rules, not forecasts")).toBeVisible();
});
