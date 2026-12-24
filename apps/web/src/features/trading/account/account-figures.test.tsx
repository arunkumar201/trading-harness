import { screen, waitFor } from "@testing-library/react";
import { expect, it, onTestFinished, vi } from "vitest";

import type { LimitUse, PaperPerformance } from "@/api/types";
import { makeAccount, makeQuote, renderPanel } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { AccountFigures } from "./account-figures";

const figure = (name: string) =>
  screen.getByText(name, { selector: "dt" }).parentElement as HTMLElement;

it("shows live equity and profit since the start, and counts held cash once", async () => {
  const account = makeAccount({
    cash: "999000",
    positions: [makePosition()],
    orders: [makeOrder()],
  });
  const { tick } = renderPanel(<AccountFigures />, { getAccount: async () => account });
  expect(await screen.findByText("₹10,00,000")).toBeInTheDocument();
  tick(makeQuote("RELIANCE", 150));
  expect(screen.getByText("₹10,00,500")).toBeInTheDocument();
  expect(figure("Total P&L")).toHaveTextContent("+₹500.00 +0.05%");
  expect(screen.getByText("₹9,99,000")).toBeInTheDocument();
});

it("shows a large amount with its last digit right", async () => {
  const account = makeAccount({ cash: "100000000.01", starting_cash: "100000000.00" });
  renderPanel(<AccountFigures />, { getAccount: async () => account });
  // Equity and cash.
  expect(await screen.findAllByTitle(/^₹10,00,00,000\.01\./)).toHaveLength(2);
  expect(screen.getByText(/^\+₹0\.01/)).toBeInTheDocument();
});

const curve = (points: [string, string][]): PaperPerformance => ({
  since: points[0]?.[0] ?? "",
  as_of: points.at(-1)?.[0] ?? "",
  sessions: points.length,
  points: points.map(([date, equity]) => ({ date, equity, benchmark: 100 })),
  total_return: { value: null, reason: "Test" },
  max_drawdown: { value: null, reason: "Test" },
  volatility: { value: null, reason: "Test" },
  sharpe: { value: null, reason: "Test" },
  benchmark: { name: "Test", note: "", total_return: { value: null, reason: "Test" } },
  excess_return: { value: null, reason: "Test" },
  source: "Test data",
  synthetic: true,
});
const lossLimit = (used: string, used_pct: number): LimitUse => ({
  name: "max_daily_loss",
  unit: "inr",
  limit: "30000.00",
  used,
  used_pct,
  subject: null,
});
const account = makeAccount({
  cash: "990000.10",
  equity: "991000.10",
  positions: [makePosition()],
});

function figures(performance: PaperPerformance, limit = lossLimit("1234.50", 4.1)) {
  return renderPanel(<AccountFigures />, {
    getAccount: async () => account,
    getPerformance: async () => performance,
    getRisk: async () => ({
      limits_version: 1,
      limits: [limit],
      exceptions: [],
      trading_state: "ACTIVE",
      trading_state_reason: null,
      synthetic: true,
      as_of: "2026-12-22",
    }),
  });
}

it("has no day's profit on the first day, and says why", async () => {
  figures(curve([["2026-12-22", "991000.10"]]));
  await screen.findByText("4.10%");
  expect(figure("Day P&L")).toHaveTextContent(
    "Day P&L–first day Starts after the first full session.",
  );
  expect(figure("Day P&L")).toHaveAttribute("title", "Starts after the first full session.");
});

it("measures the day from the close before this session, at live prices", async () => {
  const { tick } = figures(
    curve([
      ["2026-12-18", "1000000.00"],
      ["2026-12-21", "990500.05"],
      // This session's own point, which still moves.
      ["2026-12-22", "991000.10"],
    ]),
  );
  await waitFor(() => expect(figure("Day P&L")).toHaveTextContent("+₹500.05 +0.05%"));
  tick(makeQuote("RELIANCE", 20.05));
  expect(figure("Day P&L")).toHaveTextContent("-₹299.45 -0.03%");
  expect(figure("Open P&L")).toHaveTextContent("-₹799.50 -79.95%");
  expect(figure("Exposure")).toHaveTextContent("0.02%");
});

it("doesn't measure the day with a curve from another session", async () => {
  figures(
    curve([
      ["2026-12-18", "1000000.00"],
      ["2026-12-21", "990500.05"],
    ]),
  );
  await waitFor(() =>
    expect(figure("Day P&L")).toHaveTextContent("Waiting for the figures of this session."),
  );
});

it("asks again soon when the account is in a new session and the curve is not", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  onTestFinished(() => void vi.useRealTimers());
  const before = curve([
    ["2026-12-18", "1000000.00"],
    ["2026-12-21", "990500.05"],
  ]);
  const getPerformance = vi
    .fn(async () => ({
      ...before,
      as_of: "2026-12-22",
      points: [...before.points, { date: "2026-12-22", equity: "991000.10", benchmark: 100 }],
    }))
    .mockResolvedValueOnce(before);
  renderPanel(<AccountFigures />, { getAccount: async () => account, getPerformance });
  await waitFor(() => expect(figure("Day P&L")).toHaveTextContent("–updating"));
  await vi.advanceTimersByTimeAsync(2_000);
  await waitFor(() => expect(figure("Day P&L")).toHaveTextContent("+₹500.05 +0.05%"));
});

it("says in words when the day's loss is close to its limit", async () => {
  figures(curve([["2026-12-22", "991000.10"]]), lossLimit("27000.00", 90));
  await screen.findByText("90.00%");
  expect(figure("Daily loss used")).toHaveAttribute(
    "title",
    "₹27,000.00 of ₹30,000.00. Close to the limit.",
  );
});
