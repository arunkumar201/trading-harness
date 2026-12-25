import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import type { EventFilter, EventImpact, EventsData, WorldEvent } from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { chatQuestion, quotable } from "./event-text";
import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const event = (id: string, extra: Partial<WorldEvent> = {}): WorldEvent => ({
  id,
  title: `Title ${id}`,
  category: "news",
  severity: "low",
  country: "India",
  source: "Test Wire",
  url: `https://example.com/${id}`,
  occurred_at: "2026-12-22T05:00:00Z",
  available_at: "2026-12-22T05:02:00Z",
  linked_stocks: extra.impacts?.length ?? 0,
  impacts: [],
  ...extra,
});
const impact = (symbol: string, extra: Partial<EventImpact> = {}): EventImpact => ({
  symbol,
  direction: "up",
  strength: "medium",
  reason: `Reason for ${symbol}`,
  source_url: null,
  ...extra,
});
const instruments = [
  { symbol: "TCS", name: "TCS", sector: "IT", exchange: "NSE", isin: null },
  { symbol: "ONGC", name: "ONGC", sector: "Energy", exchange: "NSE", isin: null },
];
const titles = () => screen.queryAllByText(/^Title /).map(({ textContent }) => textContent);
/** Filters as the real one does. A sector is that of the stocks above. */
const backend = (events: WorldEvent[], meta: Partial<EventsData["meta"]> = {}) => ({
  listInstruments: () => Promise.resolve({ instruments, meta: SAMPLE_META }),
  getEvents: (_limit: number, filter: EventFilter = {}) =>
    Promise.resolve({
      events: events.filter(({ category, severity, impacts }) => {
        const { symbols, sector } = filter;
        const inSector = instruments.filter((stock) => stock.sector === sector);
        return (
          (!filter.category || category === filter.category) &&
          (!filter.severity || severity === filter.severity) &&
          (!symbols || impacts.some(({ symbol }) => symbols.includes(symbol))) &&
          (!sector || impacts.some(({ symbol }) => inSector.some((s) => s.symbol === symbol)))
        );
      }),
      meta: {
        source: "WorldMonitor",
        as_of: null,
        health: "ok" as const,
        detail: "",
        synthetic: false,
        ...meta,
      },
    }),
});

beforeEach(() => window.history.replaceState(null, "", "/?news=headlines"));
afterEach(() => {
  useIntents.setState({ chatDraft: null });
  useNewsSettings.setState({ stocks: "all" });
  usePreferences.setState(usePreferences.getInitialState(), true);
});

it("shows the title, source, time, country and severity in words", async () => {
  renderPanel(<NewsPanel />, backend([event("a", { severity: "high" })]));
  const item = (await screen.findByText("Title a")).closest("li") as HTMLElement;
  for (const text of ["High", "News", "India", "Test Wire", "22 Dec, 10:30 IST"]) {
    expect(within(item).getByText(text)).toBeVisible();
  }
  expect(screen.getByText("Sample data")).toBeVisible();
});

it("has no sample badge when a real backend answers", async () => {
  renderPanel(<NewsPanel />, { kind: "api", ...backend([event("a")]) });
  await screen.findByText("Title a");
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
});

it("links only to https, in a new tab that can't reach back", async () => {
  renderPanel(
    <NewsPanel />,
    backend([
      event("safe"),
      event("bad", { url: "javascript:alert(1)" }),
      event("none", { url: null }),
    ]),
  );
  const link = await screen.findByRole("link");
  expect(screen.getAllByRole("link")).toEqual([link]);
  expect(link).toHaveAttribute("href", "https://example.com/safe");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
});

it("shows markup in a title as plain text", async () => {
  const title = `<img src=x onerror="alert(1)"> <b>Bold</b>`;
  const { container } = renderPanel(<NewsPanel />, backend([event("a", { title })]));
  expect(await screen.findByText(title)).toBeVisible();
  expect(container.querySelector("img, b")).toBeNull();
});

it("puts a question with the quoted title in the chat box", async () => {
  const { user } = renderPanel(<NewsPanel />, backend([event("a", { title: "Rates\ncut" })]));
  await user.click(await screen.findByRole("button", { name: "Ask in chat" }));
  expect(useIntents.getState().chatDraft?.text).toBe(chatQuestion("Rates cut"));
});

it("filters by category", async () => {
  const { user } = renderPanel(
    <NewsPanel />,
    backend([event("a"), event("b", { category: "cyber" })]),
  );
  await screen.findByText("Title a");
  await user.click(screen.getByRole("combobox", { name: "Category" }));
  await user.click(await screen.findByRole("option", { name: "Cyber" }));
  expect(await screen.findByText("Title b")).toBeVisible();
  expect(screen.queryByText("Title a")).not.toBeInTheDocument();
  await user.click(screen.getByRole("combobox", { name: "Category" }));
  await user.click(await screen.findByRole("option", { name: "Disaster" }));
  await user.click(await screen.findByRole("button", { name: "Show all news" }));
  expect(await screen.findByText("Title a")).toBeVisible();
});

it("shows each linked stock with its reason, direction and strength", async () => {
  const impacts = [
    impact("TCS", { strength: "high", source_url: "https://example.com/why" }),
    impact("ONGC", { direction: "down", source_url: "javascript:alert(1)" }),
    impact("ITC", { direction: "unclear", strength: "low" }),
  ];
  const { user } = renderPanel(
    <NewsPanel />,
    backend([event("a", { impacts, linked_stocks: 1203, url: null }), event("b", { url: null })]),
  );
  const list = await screen.findByRole("list", { name: "Linked stocks: Title a" });
  expect(
    within(list)
      .getAllByRole("listitem")
      .map(({ textContent }) => textContent),
  ).toEqual([
    "TCS NSE Positive, strong link. Reason for TCS Source of this link (opens in a new tab)",
    "ONGC NSE Negative, medium link. Reason for ONGC",
    "ITC NSE Direction unclear, weak link. Reason for ITC",
    "and 1,200 more stocks",
  ]);
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("href", "https://example.com/why");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.queryByRole("list", { name: "Linked stocks: Title b" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "Show the ONGC NSE chart" }));
  expect(usePreferences.getState().symbol).toBe("ONGC");
});

it.each([
  `<script>alert(1)</script>`,
  `<img src=x onerror="alert(1)">`,
  `"><svg onload=alert(1)>`,
  `</p></li></ul><iframe src="https://evil.example"></iframe>`,
  `[click](javascript:alert(1)) &lt;b&gt;`,
  `{{constructor.constructor("alert(1)")()}}`,
])("shows a hostile title, source and reason as they are: %s", async (hostile) => {
  const { container } = renderPanel(
    <NewsPanel />,
    backend([
      event("a", {
        title: hostile,
        source: hostile,
        country: hostile,
        url: null,
        impacts: [impact("TCS", { reason: hostile })],
      }),
    ]),
  );
  expect(await screen.findAllByText(hostile)).toHaveLength(4);
  expect(container.querySelector("script, img, iframe, a, b, [onload], [onerror]")).toBeNull();
});

it("filters by the watchlist, a sector and severity, and remembers the stocks", async () => {
  usePreferences.setState({ watchlist: ["BSE:TCS"] });
  const { user, unmount } = renderPanel(
    <NewsPanel />,
    backend([
      event("tech", { impacts: [impact("TCS")] }),
      event("oil", { impacts: [impact("ONGC")], severity: "high" }),
      event("none"),
    ]),
  );
  const pick = async (filter: string, option: string) => {
    await user.click(screen.getByRole("combobox", { name: filter }));
    await user.click(await screen.findByRole("option", { name: option }));
  };
  await screen.findByText("Title none");
  await pick("Stocks", "Watchlist");
  await waitFor(() => expect(titles()).toEqual(["Title tech"]));
  await pick("Stocks", "Energy");
  await waitFor(() => expect(titles()).toEqual(["Title oil"]));
  await pick("Severity", "Low");
  expect(await screen.findByText("No news fits these filters")).toBeVisible();
  // The address follows a moment later.
  await waitFor(() =>
    expect(Object.fromEntries(new URLSearchParams(window.location.search))).toEqual({
      news: "headlines",
      news_severity: "low",
      news_stocks: "sector:Energy",
    }),
  );
  unmount();
  window.history.replaceState(null, "", "/?news=headlines");
  renderPanel(<NewsPanel />, backend([event("oil", { impacts: [impact("ONGC")] })]));
  expect(await screen.findByRole("combobox", { name: "Stocks" })).toHaveTextContent("Energy");
  await waitFor(() => expect(window.location.search).toContain("news_stocks=sector:Energy"));
});

it("says that the watchlist is empty instead of showing all news", async () => {
  usePreferences.setState({ watchlist: [] });
  useNewsSettings.setState({ stocks: "watchlist" });
  const { user } = renderPanel(<NewsPanel />, backend([event("a")]));
  expect(await screen.findByText("Your watchlist is empty")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Show all stocks" }));
  expect(await screen.findByText("Title a")).toBeVisible();
});

it("goes on showing stored news while WorldMonitor is down", async () => {
  renderPanel(<NewsPanel />, backend([event("a")], { health: "down", detail: "Timed out." }));
  expect(await screen.findByText("Title a")).toBeVisible();
  expect(screen.getByText(/World news isn't coming through in full/)).toBeVisible();
  expect(screen.getByText(/Timed out\./)).toBeVisible();
});

it("says when WorldMonitor isn't connected, is down, or can't be asked", async () => {
  const off = renderPanel(<NewsPanel />, backend([], { health: "not_configured", detail: "Off." }));
  expect(await screen.findByText("World news is not connected")).toBeVisible();
  expect(screen.getByText(/Whoever runs this server can turn it on/)).toBeVisible();
  off.unmount();

  const down = renderPanel(<NewsPanel />, backend([], { health: "down", detail: "Timed out." }));
  expect(await screen.findByText(/World news isn't coming through in full/)).toBeVisible();
  expect(screen.getByText(/Timed out\./)).toBeVisible();
  down.unmount();

  renderPanel(<NewsPanel />, {
    getEvents: () => Promise.reject(new ApiError("down", "The backend is down.")),
  });
  expect(await screen.findByText("The backend is down.")).toBeVisible();
  expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
});

it("goes on showing stored news after WorldMonitor is switched off, and says so", async () => {
  renderPanel(
    <NewsPanel />,
    backend([event("a")], { health: "not_configured", detail: "Set it." }),
  );
  expect(await screen.findByText("Title a")).toBeVisible();
  expect(screen.getByText("World news is not connected.")).toBeVisible();
  expect(screen.getByRole("combobox", { name: "Severity" })).toBeVisible();
});

it("marks made-up headlines from a real backend, and says why they are here", async () => {
  const made = { health: "not_configured" as const, synthetic: true, source: "Sample news" };
  const api = { kind: "api" as const, ...backend([event("a")], made) };
  const headlines = renderPanel(<NewsPanel />, api);
  expect(await screen.findByText("Title a")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(screen.getByText(/None of these headlines happened/)).toBeVisible();
  headlines.unmount();

  // Beside parts that are real, the row itself has the mark.
  window.history.replaceState(null, "", "/?news=all");
  renderPanel(<NewsPanel />, {
    ...api,
    getImpacts: () =>
      Promise.resolve({
        events: [],
        note: "",
        meta: {
          source: "Real",
          as_of: null,
          synthetic: false,
          stocks_synthetic: false,
          detail: "",
        },
      }),
  });
  const row = (await screen.findByText("Title a")).closest("li") as HTMLElement;
  expect(await within(row).findByText("Sample")).toBeVisible();
});

it("knows the choice of an older version of the app", async () => {
  localStorage.setItem("harness.news", JSON.stringify({ state: { stocks: "mine" }, version: 1 }));
  await useNewsSettings.persist.rehydrate();
  expect(useNewsSettings.getState().stocks).toBe("watchlist");
});

describe("event text", () => {
  it("makes one short line that stays inside its quotes", () => {
    expect(quotable('  One\r\n"two"\u2028\u202Ethree ')).toBe("One 'two' three");
    const long = quotable("a".repeat(500));
    expect([...long]).toHaveLength(200);
    expect(long.endsWith("…")).toBe(true);
  });
});

it("writes out the country code that the backend sends", async () => {
  renderPanel(<NewsPanel />, backend([event("a", { country: "IN" })]));
  expect(await screen.findByText("India")).toBeVisible();
});
