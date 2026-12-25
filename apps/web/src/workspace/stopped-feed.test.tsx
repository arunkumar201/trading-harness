import { act, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { QuoteStreamHandlers } from "@/api/client";
import { createHttpApi } from "@/api/http";
import { eventStream, fakeBackend, META } from "@/api/http/fake-backend";
import { createSampleApi } from "@/api/sample";
import { AccountScreen } from "@/features/account";
import { ChartPanel } from "@/features/chart";
import { InfoScreen } from "@/features/info";
import { ScreenerPanel } from "@/features/screener";
import { OrderTicketPanel, PositionsPanel } from "@/features/trading";
import { WatchlistPanel } from "@/features/watchlist";
import { makeAccount, makeQuote, renderPanel, SAMPLE_META } from "@/test/render";

import { usePreferences } from "./preferences";
import { StatusMenu } from "./status-menu";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));

const NOW = Date.parse("2026-12-22T10:00:00+05:30");
const initial = usePreferences.getState();

beforeEach(() => {
  vi.useFakeTimers({ now: NOW });
  usePreferences.setState({ watchlist: ["TCS", "INFY"], symbol: "TCS" });
});
afterEach(() => {
  vi.useRealTimers();
  usePreferences.setState(initial, true);
});

const wait = (ms = 0) => act(() => vi.advanceTimersByTimeAsync(ms));
const row = (symbol: string) => screen.getByRole("button", { name: new RegExp(`^${symbol}`) });
const batch = (last: number, extra = {}) => ({
  quotes: ["TCS", "INFY"].map((symbol) => makeQuote(symbol, last, { time: Date.now(), ...extra })),
  meta: { ...META, synthetic: false },
});

/** The top bar and the watchlist on the real HTTP adapter, with streams that the test controls. */
async function open() {
  const streams = [eventStream(), eventStream()];
  let next = 0;
  const { fetch } = fakeBackend(({ path }) =>
    path.includes("/market/stream") ? (streams[next++]?.response ?? "hang") : "hang",
  );
  const { streamQuotes } = createHttpApi({ fetch });
  renderPanel(
    <>
      <StatusMenu />
      <WatchlistPanel />
    </>,
    { streamQuotes },
  );
  await wait(50);
  return streams as [ReturnType<typeof eventStream>, ReturnType<typeof eventStream>];
}

it("says that prices stopped when the stream goes quiet, and shows the age of each", async () => {
  const [stream] = await open();
  stream.send("quotes", batch(100));
  await wait();
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  expect(screen.queryByText(/^Stale/)).toBeNull();
  // Quiet stocks on a stream that shows signs of life are no fault.
  for (let second = 0; second < 30; second += 2) {
    await wait(2000);
    stream.raw(": still working\n\n");
  }
  await wait(3000);
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  expect(screen.queryByText(/^Stale/)).toBeNull();
  // The connection stays open, but nothing at all comes: 5 seconds after the last of it.
  await wait(2000);
  expect(screen.getByRole("button", { name: "Prices stopped" })).toBeVisible();
  expect(row("TCS")).toHaveTextContent(/100\.00.*Stale 3[45] s/);
  expect(row("INFY")).toHaveTextContent(/Stale 3[45] s/);
  stream.send("quotes", batch(101));
  await wait();
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  expect(screen.queryByText(/^Stale/)).toBeNull();
});

it("stays live on the sample market, whose prices show their own signs of life", async () => {
  const { streamQuotes } = createSampleApi({ storage: null, latencyMs: 0 });
  renderPanel(
    <>
      <StatusMenu />
      <WatchlistPanel />
    </>,
    { streamQuotes },
  );
  for (let second = 0; second < 30; second++) {
    await wait(1000);
    expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  }
  expect(screen.queryByText(/^Stale/)).toBeNull();
});

it("marks prices while the connection is down and clears the marks when it is back", async () => {
  const [first, second] = await open();
  first.send("quotes", batch(100));
  await wait();
  first.fail();
  await wait();
  expect(screen.getByRole("button", { name: "Prices offline" })).toBeVisible();
  // The second stream opens within a second, but has nothing to say yet.
  await wait(5000);
  expect(screen.getByRole("button", { name: "Connecting" })).toBeVisible();
  expect(row("TCS")).toHaveTextContent(/Stale [45] s/);
  second.send("quotes", batch(102));
  await wait();
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  expect(row("TCS")).toHaveTextContent("102.00");
  expect(screen.queryByText(/^Stale/)).toBeNull();
});

it.each([
  ["suspect", "Suspect"],
  ["a word from a newer backend", "Suspect"],
  ["simulated", "Simulated"],
])("shows a price of quality %s as %s, in words", async (quality, word) => {
  const [stream] = await open();
  stream.send("quotes", batch(100, { quality }));
  await wait();
  expect(row("TCS")).toHaveTextContent(word);
  stream.send("quotes", batch(101, { quality: "ok" }));
  await wait();
  expect(row("TCS")).not.toHaveTextContent(word);
});

it("shows the age of a stopped price in every panel that has live prices", async () => {
  // jsdom has no layout, and the screener draws only the rows that fit.
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(400);
  const api = createSampleApi({ storage: null, latencyMs: 0 });
  const { positions } = await api.getAccount();
  expect(positions.length).toBeGreaterThan(0);
  const panels = {
    chart: <ChartPanel />,
    watchlist: <WatchlistPanel />,
    ticket: <OrderTicketPanel />,
    positions: <PositionsPanel />,
    screener: <ScreenerPanel />,
  };
  renderPanel(
    Object.entries(panels).map(([name, panel]) => (
      <div key={name} data-testid={name}>
        {panel}
      </div>
    )),
    {
      ...api,
      // Sends each price once, and then nothing on an open connection.
      streamQuotes: (symbols, { onState, onQuotes }) => {
        onState("live");
        const quotes = symbols.map((symbol) => makeQuote(symbol, 100, { time: NOW }));
        onQuotes({ quotes, meta: SAMPLE_META });
        return () => {};
      },
    },
  );
  await wait(1000);
  expect(screen.queryByText(/^Stale/)).toBeNull();
  // The last prices come just after the panels have asked for their symbols.
  await wait(4100);
  for (const name of Object.keys(panels)) {
    expect(within(screen.getByTestId(name)).queryAllByText(/^Stale \d+ s$/), name).not.toEqual([]);
  }
});

describe("the sample badge beside the state of the prices", () => {
  const sampleFeed = {
    getAccount: async () => makeAccount(),
    streamQuotes: (symbols: readonly string[], { onState, onQuotes }: QuoteStreamHandlers) => {
      onState("live");
      onQuotes({ quotes: symbols.map((symbol) => makeQuote(symbol, 100)), meta: SAMPLE_META });
      return () => {};
    },
  };

  it.each(["/account", "/help", "/status"])(
    "shows on %s, which has no account strip",
    async (path) => {
      renderPanel(
        path === "/account" ? <AccountScreen path={path} /> : <InfoScreen path={path} />,
        sampleFeed,
      );
      await wait(1000);
      const bar = within(screen.getByRole("banner"));
      expect(bar.getByRole("button", { name: "Prices live" })).toBeVisible();
      // Under the bar, which has no room for it on a phone, and shown at every width.
      expect(screen.getByText("Sample market")).not.toHaveClass("hidden");
    },
  );

  it("is left to the account strip in the workspace", async () => {
    renderPanel(<StatusMenu />, sampleFeed);
    await wait(1000);
    expect(screen.queryByText("Sample market")).toBeNull();
  });
});
