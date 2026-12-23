import { act, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { createHttpApi } from "@/api/http";
import { eventStream, fakeBackend, META } from "@/api/http/fake-backend";
import { createSampleApi } from "@/api/sample";
import { ChartPanel } from "@/features/chart";
import { ScreenerPanel } from "@/features/screener";
import { OrderTicketPanel, PositionsPanel } from "@/features/trading";
import { WatchlistPanel } from "@/features/watchlist";
import { makeQuote, renderPanel, SAMPLE_META } from "@/test/render";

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

it("says within 5 seconds that prices stopped, and shows the age of each", async () => {
  const [stream] = await open();
  stream.send("quotes", batch(100));
  await wait();
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
  expect(screen.queryByText(/^Stale/)).toBeNull();
  // The connection stays open and even shows signs of life, but no price comes.
  stream.raw(": ping\n\n");
  await wait(5000);
  expect(screen.getByRole("button", { name: "Prices stopped" })).toBeVisible();
  expect(row("TCS")).toHaveTextContent(/100\.00.*Stale [45] s/);
  expect(row("INFY")).toHaveTextContent(/Stale [45] s/);
  await wait(10_000);
  expect(row("TCS")).toHaveTextContent(/Stale 1[45] s/);
  stream.send("quotes", batch(101));
  await wait();
  expect(screen.getByRole("button", { name: "Prices live" })).toBeVisible();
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
  await wait(5000);
  for (const name of Object.keys(panels)) {
    expect(within(screen.getByTestId(name)).queryAllByText(/^Stale \d s$/), name).not.toEqual([]);
  }
});
