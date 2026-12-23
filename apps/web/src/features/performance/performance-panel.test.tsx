import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { PaperPerformance } from "@/api/types";
import { charts } from "@/features/chart/fake-chart-library";
import { renderPanel } from "@/test/render";

import { PerformancePanel } from "./index";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));

const performance: PaperPerformance = {
  since: "2026-12-18",
  as_of: "2026-12-22",
  sessions: 3,
  points: [
    { date: "2026-12-18", equity: "200000.00", benchmark: 100 },
    { date: "2026-12-21", equity: "210000.00", benchmark: null },
    { date: "2026-12-22", equity: "205000.00", benchmark: 104 },
  ],
  total_return: { value: 0.025, reason: null },
  max_drawdown: { value: -0.0238, reason: null },
  volatility: { value: null, reason: "Needs 21 sessions, and there are 3." },
  sharpe: { value: null, reason: "Needs 21 sessions, and there are 3." },
  benchmark: {
    name: "Equal weight of every listed stock",
    note: "Without charges.",
    total_return: { value: 0.04, reason: null },
  },
  excess_return: { value: -0.015, reason: null },
  source: "Test data",
  synthetic: true,
};
const backend = (extra: Partial<PaperPerformance> = {}): Partial<HarnessApi> => ({
  getPerformance: () => Promise.resolve({ ...performance, ...extra }),
});
const figure = (name: string) => screen.getByText(name, { selector: "dt" }).parentElement;

it("shows each figure, and the reason where there is none", async () => {
  renderPanel(<PerformancePanel />, backend());
  expect(screen.getByRole("status")).toHaveTextContent("Loading performance");
  await screen.findByText("Total return");
  expect(figure("Total return")).toHaveTextContent("+2.50%");
  expect(figure("Benchmark return")).toHaveTextContent("+4.00%");
  expect(figure("Against the benchmark")).toHaveTextContent("-1.50%");
  expect(figure("Largest fall")).toHaveTextContent("-2.38%");
  expect(figure("Volatility a year")).toHaveTextContent("–Needs 21 sessions, and there are 3.");
  expect(figure("Sharpe ratio")).toHaveTextContent("–Needs 21 sessions, and there are 3.");
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(screen.getByText("Paper money")).toBeVisible();
});

it("draws the account beside a benchmark that started with the same money", async () => {
  renderPanel(<PerformancePanel />, backend());
  const curve = await screen.findByRole("figure", { name: "Value of the paper account over time" });
  expect(within(curve).getByText("₹2,05,000")).toBeVisible();
  expect(within(curve).getByText("₹2,08,000")).toBeVisible();
  const drawn = [...(charts.at(-1)?.all ?? [])].map((series) => series.data);
  expect(drawn).toEqual([
    [
      { time: "2026-12-18", value: 200_000 },
      { time: "2026-12-21" },
      { time: "2026-12-22", value: 208_000 },
    ],
    [
      { time: "2026-12-18", value: 200_000 },
      { time: "2026-12-21", value: 210_000 },
      { time: "2026-12-22", value: 205_000 },
    ],
  ]);
});

it("has no curve in the first session, and no sample badge on real prices", async () => {
  renderPanel(
    <PerformancePanel />,
    backend({ sessions: 1, points: performance.points.slice(0, 1), synthetic: false }),
  );
  expect(await screen.findByText(/The curve starts with/)).toBeVisible();
  expect(screen.getByText("1 session")).toBeVisible();
  expect(screen.queryByRole("figure")).not.toBeInTheDocument();
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
});

it("says when there is nothing yet, and offers to try again after an error", async () => {
  const empty = renderPanel(<PerformancePanel />, backend({ points: [] }));
  expect(await screen.findByText("No performance yet")).toBeVisible();
  empty.unmount();

  const getPerformance = vi
    .fn<HarnessApi["getPerformance"]>()
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."))
    .mockResolvedValue(performance);
  const { user } = renderPanel(<PerformancePanel />, { getPerformance });
  expect(await screen.findByRole("alert")).toHaveTextContent("The backend is down.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("Total return")).toBeVisible();
});
