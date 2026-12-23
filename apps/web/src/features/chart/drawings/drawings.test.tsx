import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { Bar } from "@/api/types";
import { makeAccount, renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { ChartPanel } from "../chart-panel";
import { charts } from "../fake-chart-library";
import { day, makeBar } from "../fixtures";
import { MOST_DRAWINGS, useDrawings } from "./store";

vi.mock("lightweight-charts", () => import("../fake-chart-library"));

const LAST = day("2026-12-22");
const DAY = 86_400;
const BARS: Bar[] = Array.from({ length: 100 }, (_, i) => makeBar(LAST - (99 - i) * DAY, 100 + i));

const backend: Partial<HarnessApi> = {
  getBars: (symbol, timeframe) =>
    Promise.resolve({ symbol, timeframe, bars: BARS, meta: SAMPLE_META }),
  getAccount: () => Promise.resolve(makeAccount()),
  listInstruments: () => Promise.resolve({ meta: SAMPLE_META, instruments: [] }),
};

async function open() {
  const view = renderPanel(<ChartPanel />, backend);
  await screen.findByTestId("chart-legend");
  return view;
}
type User = Awaited<ReturnType<typeof open>>["user"];

const canvas = () => screen.getByRole("application");
const status = () => screen.getByRole("status", { name: "Drawing" });
const saved = (symbol = "TCS") => useDrawings.getState().bySymbol[symbol] ?? [];
const chart = () => {
  const last = charts.at(-1);
  if (!last) throw new Error("no chart was made");
  return last;
};

async function choose(user: User, name: string) {
  await user.click(screen.getByRole("button", { name: "Draw" }));
  await user.click(screen.getByRole("button", { name }));
  await waitFor(() => expect(canvas()).toHaveFocus());
}

beforeEach(() => {
  charts.length = 0;
  usePreferences.setState({ symbol: "TCS", timeframe: "1d" });
  useIntents.setState({ drawTool: null, ticket: null });
  useDrawings.setState({ bySymbol: {} });
});

it("draws a trend line with the keyboard and keeps it by time and price", async () => {
  const { user } = await open();
  await user.tab();
  screen.getByRole("button", { name: "Draw" }).focus();
  await user.keyboard("{Enter}");
  await waitFor(() => expect(screen.getByRole("button", { name: "Trend line" })).toHaveFocus());
  await user.keyboard("{Enter}");
  await waitFor(() => expect(canvas()).toHaveFocus());
  expect(status()).toHaveTextContent("Trend line. Pick the first point");

  // The first press shows where it starts, on the last bar.
  await user.keyboard("{ArrowLeft}");
  expect(status()).toHaveTextContent(/22 Dec,? 2026 at 199\.00/);
  await user.keyboard("{Shift>}{ArrowLeft}{ArrowLeft}{/Shift}{Enter}");
  expect(status()).toHaveTextContent("Pick the second point");
  await user.keyboard("{ArrowRight}{ArrowUp}{Enter}");

  const [line] = saved();
  expect(line).toMatchObject({
    kind: "trend",
    from: { time: LAST - 10 * DAY, price: 199 },
    to: { time: LAST - 9 * DAY },
  });
  expect(line?.kind === "trend" && line.to.price).toBeGreaterThan(199);
  expect(status()).toHaveTextContent(/^Added: Trend line from/);
  expect(useIntents.getState().drawTool).toBeNull();
  expect(chart().time.setVisibleLogicalRange).not.toHaveBeenCalled();
});

it("draws a range with two presses of the pointer and a level with one", async () => {
  const { user } = await open();
  await choose(user, "Range");
  act(() => chart().click(10, 150, 1));
  expect(status()).toHaveTextContent("Pick the first point");
  act(() => chart().click(10.3, 150));
  act(() => chart().click(500, 170.123));
  await choose(user, "Level");
  act(() => chart().click(3, 160));
  expect(saved()).toEqual([
    {
      id: expect.any(String),
      kind: "range",
      from: { time: LAST - 89 * DAY, price: 150 },
      to: { time: LAST, price: 170.12 },
    },
    { id: expect.any(String), kind: "level", price: 160 },
  ]);
  act(() => chart().click(3, 170));
  expect(saved()).toHaveLength(2);
});

it("leaves nothing behind after Escape or a change of stock", async () => {
  const { user } = await open();
  await choose(user, "Trend line");
  await user.keyboard("{Enter}{Enter}");
  expect(status()).toHaveTextContent("Pick the second point");
  await user.keyboard("{Escape}");
  expect(status()).toHaveTextContent("Stopped drawing.");

  await choose(user, "Trend line");
  await user.keyboard("{Enter}{Enter}");
  act(() => usePreferences.getState().setSymbol("INFY"));
  await waitFor(() => expect(status()).toHaveTextContent("Pick the first point"));
  expect(useDrawings.getState().bySymbol).toEqual({});
});

it("shows each stock its own drawings and deletes one", async () => {
  useDrawings.getState().add("TCS", { id: "a", kind: "level", price: 150 });
  useDrawings.getState().add("INFY", { id: "b", kind: "level", price: 90 });
  const { user } = await open();
  await user.click(screen.getByRole("button", { name: "Draw" }));
  const list = screen.getByRole("list", { name: "Drawings on TCS" });
  expect(
    within(list)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Level at 150.00"]);
  await user.click(within(list).getByRole("button", { name: "Delete Level at 150.00" }));
  expect(screen.getByText(/Nothing is drawn on TCS yet/)).toBeVisible();
  expect(screen.getByRole("button", { name: "Trend line" })).toHaveFocus();
  expect(useDrawings.getState().bySymbol).toEqual({
    INFY: [{ id: "b", kind: "level", price: 90 }],
  });
});

it("says when a drawing is outside the bars of this timeframe", async () => {
  const from = { time: LAST - 900 * DAY, price: 10 };
  useDrawings.getState().add("TCS", { id: "a", kind: "trend", from, to: { time: LAST, price: 9 } });
  const { user } = await open();
  await user.click(screen.getByRole("button", { name: "Draw" }));
  expect(screen.getByText(/Not shown: outside the bars/)).toBeVisible();
});

it("keeps drawings after a change between candles and a line", async () => {
  useDrawings.getState().add("TCS", { id: "a", kind: "level", price: 150 });
  const { user } = await open();
  await user.click(screen.getByRole("radio", { name: "Line" }));
  const holding = [...chart().all].filter((series) => series.primitives.size);
  expect(holding.map((series) => series.type)).toEqual(["Line"]);
});

it("stops at the most drawings a stock can have", async () => {
  for (let i = 0; i < MOST_DRAWINGS; i++) {
    useDrawings.getState().add("TCS", { id: `${i}`, kind: "level", price: i + 1 });
  }
  const { user } = await open();
  await choose(user, "Level");
  act(() => chart().click(3, 160));
  expect(saved()).toHaveLength(MOST_DRAWINGS);
  expect(status()).toHaveTextContent("Not added.");
});

it("fills in the ticket with B and S, but not while drawing", async () => {
  const { user } = await open();
  act(() => canvas().focus());
  await user.keyboard("s");
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL" });
  useIntents.setState({ ticket: null });
  await choose(user, "Level");
  await user.keyboard("b");
  expect(useIntents.getState().ticket).toBeNull();
});

it("reads what was saved and drops only what is broken", async () => {
  const good = { id: "a", kind: "level", price: 150 };
  const saved = {
    TCS: [good, { id: "b", kind: "level", price: "150" }, { id: "c", kind: "fan" }, null],
    INFY: "nothing",
  };
  localStorage.setItem(
    "harness.drawings",
    JSON.stringify({ version: 1, state: { bySymbol: saved } }),
  );
  await useDrawings.persist.rehydrate();
  expect(useDrawings.getState().bySymbol).toEqual({ TCS: [good] });
});
