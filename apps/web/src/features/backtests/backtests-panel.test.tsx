import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type { BacktestRun, BacktestRunSummary, BacktestSpec } from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { BacktestsPanel } from ".";
import { compare } from "./comparison";
import { DEFAULTS, toSpec, useFormValues, validate } from "./form-state";

const chart = vi.hoisted(() => ({ remove: vi.fn(), setData: vi.fn(), color: vi.fn() }));

// jsdom has no canvas.
vi.mock("lightweight-charts", () => ({
  ColorType: { Solid: "solid" },
  LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 },
  LineSeries: "Line",
  createChart: () => ({
    addSeries: () => ({ setData: chart.setData, applyOptions: chart.color }),
    applyOptions: () => {},
    timeScale: () => ({ fitContent: () => {} }),
    subscribeCrosshairMove: () => {},
    remove: chart.remove,
  }),
}));

function makeRun(id: string, spec: Partial<BacktestSpec> = {}): BacktestRun {
  return {
    id,
    created_at: "2026-12-22T06:00:00Z",
    report: {
      spec: { ...toSpec(DEFAULTS), ...spec },
      metrics: {
        net_cagr: 0.12,
        gross_cagr: 0.14,
        net_sharpe: 0.8,
        net_max_drawdown: 0.25,
        annual_turnover: 3.5,
        cost_drag: 0.02,
        total_cost_inr: 45_000,
        final_net_value: 1_210_000,
      },
      costs: {
        brokerage: 0,
        stt: 20_000,
        exchange: 1000,
        sebi: 100,
        gst: 900,
        stamp_duty: 3000,
        slippage: 20_000,
      },
      equity: [
        { date: "2024-12-20", gross: 1, net: 1, benchmark: 1 },
        { date: "2025-12-20", gross: 1.1, net: 1.05, benchmark: 0.9 },
        { date: "2026-12-20", gross: 1.25, net: 1.21, benchmark: 1.1 },
      ],
      folds: [
        {
          fold: 1,
          test_start: "2025-01-01",
          test_end: "2025-12-31",
          net_return: 0.05,
          benchmark_return: 0.08,
          net_sharpe: 0.4,
        },
      ],
      warnings: ["The stock list is today's, so failed companies are missing."],
      meta: SAMPLE_META,
    },
  };
}

const summary = (id: string): BacktestRunSummary => ({
  id,
  created_at: "2026-12-22T06:00:00Z",
  strategy: "momentum",
  metrics: makeRun(id).report.metrics,
  synthetic: true,
});

beforeEach(() => {
  useFormValues.setState(DEFAULTS);
  useIntents.setState({ backtestId: null });
  usePreferences.setState({ dockTab: "backtests" });
});

it("runs a backtest with the values in the form and shows the result", async () => {
  const runBacktest = vi.fn(async (spec: BacktestSpec) => makeRun("new", spec));
  const { user } = renderPanel(<BacktestsPanel />, { listBacktests: async () => [], runBacktest });
  expect(await screen.findByText("No backtest to show")).toBeVisible();
  const lookback = screen.getByLabelText("Lookback, sessions");
  await user.clear(lookback);
  await user.type(lookback, "60");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(runBacktest).toHaveBeenCalledWith({
    strategy: "momentum",
    symbols: null,
    start: null,
    end: null,
    lookback: 60,
    top_n: 5,
    rebalance_days: 21,
    initial_capital: 1_000_000,
    costs: "zerodha",
    slippage_bps: 5,
  });
  const result = within(screen.getByRole("region", { name: "Result" }));
  expect(await result.findByText("+12.00%")).toBeVisible();
  expect(result.getByText("-25.00%")).toBeVisible();
  expect(result.getByText("Benchmark -10.00%")).toBeVisible();
  expect(result.getByText("Benchmark ₹11,00,000")).toBeVisible();
  expect(result.getByText("Past results do not promise future ones.")).toBeVisible();
  expect(result.getByText(/failed companies are missing/)).toBeVisible();
  expect(result.getByText("Sample data")).toBeVisible();
  expect(result.getByRole("row", { name: /\+5.00% \+8.00% -3.00% 0.40/ })).toBeVisible();
  expect(result.getByRole("row", { name: "Slippage ₹20,000 44.44%" })).toBeVisible();
  const legend = within(result.getByRole("figure"));
  for (const name of ["After costs", "Before costs", "Benchmark"]) {
    expect(legend.getByText(name)).toBeVisible();
  }
});

it("explains a wrong value next to its field and does not run", async () => {
  const runBacktest = vi.fn();
  const { user } = renderPanel(<BacktestsPanel />, { listBacktests: async () => [], runBacktest });
  const held = screen.getByLabelText("Stocks to hold");
  await user.clear(held);
  await user.type(held, "2.5");
  await user.type(screen.getByLabelText("From (optional)"), "2026-01-10");
  await user.type(screen.getByLabelText("To (optional)"), "2026-01-01");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(held).toHaveAccessibleDescription("Enter a whole number from 1 to 200.");
  expect(held).toHaveFocus();
  expect(screen.getByText("Pick a day after the start.")).toBeVisible();
  expect(runBacktest).not.toHaveBeenCalled();
});

it("accepts every value that the backend accepts", () => {
  const smallest = { lookback: "2", top_n: "1", slippage_bps: "0", initial_capital: "10000" };
  const largest = {
    lookback: "756",
    top_n: "200",
    slippage_bps: "500",
    initial_capital: "1000000000000",
  };
  for (const values of [smallest, largest]) {
    expect(validate({ ...DEFAULTS, ...values }, "2026-12-22")).toEqual({});
  }
});

it("shows a dash for a number that can't be worked out", async () => {
  const run = makeRun("a");
  run.report.metrics.net_sharpe = null;
  run.report.metrics.final_net_value = null;
  for (const fold of run.report.folds) fold.net_return = null;
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  expect(await screen.findByRole("row", { name: /– \+8.00% – 0.40/ })).toBeVisible();
});

it("shows why a run failed and lets the person run again", async () => {
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    runBacktest: () => Promise.reject(new ApiError("no_history", "Not enough price history.")),
  });
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not enough price history.");
  expect(screen.getByRole("button", { name: "Run backtest" })).toBeEnabled();
});

it("opens the newest run, one from the list, and one another panel asks for", async () => {
  const getBacktest = vi.fn(async (id: string) => makeRun(id));
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("b"), summary("a")],
    getBacktest,
  });
  const list = within(await screen.findByRole("list", { name: "Earlier backtests" }));
  const [newest, older] = list.getAllByRole("button");
  expect(newest).toHaveAttribute("aria-current", "true");
  await user.click(older as HTMLElement);
  expect(older).toHaveAttribute("aria-current", "true");
  act(() => useIntents.getState().openBacktest("z"));
  await waitFor(() => expect(getBacktest.mock.calls.map(([id]) => id)).toEqual(["b", "a", "z"]));
});

it("repaints the chart when the theme changes and removes it at the end", async () => {
  chart.color.mockClear();
  const { unmount } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async (id) => makeRun(id),
  });
  await screen.findByRole("figure");
  const before = chart.color.mock.calls.length;
  document.documentElement.classList.add("dark");
  await waitFor(() => expect(chart.color.mock.calls.length).toBe(before + 3));
  document.documentElement.classList.remove("dark");
  unmount();
  expect(chart.remove).toHaveBeenCalled();
});

it("gives the same benchmark numbers for a curve in rupees and in multiples", () => {
  const { report } = makeRun("a");
  const inRupees = report.equity.map((point) => ({
    ...point,
    gross: point.gross * 1e6,
    net: point.net * 1e6,
    benchmark: point.benchmark * 1e6,
  }));
  const plain = compare(report);
  expect(plain.benchmarkFinal).toBeCloseTo(1_100_000);
  expect(plain.benchmarkCagr).toBeCloseTo(0.0488, 3);
  expect(compare({ ...report, equity: inRupees }).benchmarkFinal).toBeCloseTo(1_100_000);
});
