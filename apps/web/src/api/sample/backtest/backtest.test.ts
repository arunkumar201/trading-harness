import { expect, it } from "vitest";

import type { HarnessApi } from "../../client";
import { BACKTEST_NUMBERS, STRATEGIES, type BacktestMetrics, type BacktestSpec } from "../../types";
import { testApi } from "../testing";
import { cagr, maxDrawdown } from "./metrics";
import type { PricePanel } from "./panel";
import { chooseTargets } from "./signals";
import { simulate } from "./simulate";
import { checkSpec } from "./spec";

const runBacktest = async (api: HarnessApi, wanted: BacktestSpec) => {
  const { run } = await api.startBacktest(wanted);
  if (!run) throw new Error("the sample backend answers with the finished run");
  return run;
};

const spec = (changes: Partial<BacktestSpec> = {}): BacktestSpec => ({
  strategy: "momentum",
  symbols: null,
  start: null,
  end: null,
  lookback: 60,
  top_n: 10,
  rebalance_days: 21,
  initial_capital: 1_000_000,
  costs: "zerodha",
  slippage_bps: 5,
  ...changes,
});

function panel(days: number, changeFrom = Infinity): PricePanel {
  const symbols = ["A", "B", "C", "D"];
  const path = (s: number, phase: number) =>
    Float64Array.from({ length: days }, (_, day) => {
      const price = 100 + 20 * Math.sin((day + phase) / (4 + s)) + s;
      return day >= changeFrom ? price * (s % 2 ? 3 : 0.2) : price;
    });
  return {
    dates: Array.from({ length: days }, (_, day) => `day ${day}`),
    symbols,
    open: symbols.map((_, s) => path(s, 0.5)),
    close: symbols.map((_, s) => path(s, 0)),
  };
}

it.each(STRATEGIES)("%s never looks ahead", (strategy) => {
  const plan = spec({ strategy, lookback: 5, top_n: 2, rebalance_days: 3 });
  const real = panel(80);
  for (let day = 10; day < 80; day += 7) {
    // Everything from this morning on is different, and the choice for this morning is not.
    const changed = panel(80, day);
    expect(chooseTargets(changed, day, plan)).toEqual(chooseTargets(real, day, plan));
    const run = (prices: PricePanel) => {
      const targets = new Map<number, number[]>();
      for (let i = 6; i < 80; i += 3) targets.set(i, chooseTargets(prices, i, plan));
      const friction = { charges: true, slippageBps: 5 };
      return simulate(prices, targets, 1_000_000, { from: 6, to: 79 }, friction).equity;
    };
    expect(run(changed).slice(0, day - 6)).toEqual(run(real).slice(0, day - 6));
  }
});

it("reads yesterday's close, not an older one", () => {
  const real = panel(40);
  const jump = panel(40);
  jump.close[3]?.fill(1000, 29, 30);
  const plan = { strategy: "momentum", lookback: 5, top_n: 1 } as const;
  expect(chooseTargets(jump, 30, plan)).toEqual([3]);
  expect(chooseTargets(jump, 29, plan)).toEqual(chooseTargets(real, 29, plan));
});

it.each(STRATEGIES)("runs %s with costs, a benchmark and four folds", async (strategy) => {
  const { report } = await runBacktest(testApi(), spec({ strategy }));
  const { costs, equity, folds, warnings, meta } = report;
  // The sample always has these numbers. Only the real backend may leave one out.
  const metrics = report.metrics as Record<keyof BacktestMetrics, number>;
  expect(metrics.net_cagr).toBeLessThan(metrics.gross_cagr);
  expect(metrics.cost_drag).toBeCloseTo(metrics.gross_cagr - metrics.net_cagr, 10);
  expect(metrics.net_max_drawdown).toBeLessThan(0);
  expect(metrics.net_max_drawdown).toBeGreaterThan(-1);
  expect(metrics.annual_turnover).toBeGreaterThan(0);
  expect(metrics.total_cost_inr).toBeCloseTo(
    Object.values(costs).reduce((sum, cost) => sum + cost, 0),
    6,
  );
  expect(costs.brokerage).toBe(0);
  expect(costs.stt).toBeGreaterThan(costs.stamp_duty);
  expect(equity.at(-1)?.net).toBeCloseTo(metrics.final_net_value, 1);
  expect(folds.map(({ fold }) => fold)).toEqual([1, 2, 3, 4]);
  expect(folds[0]?.test_start).toBe(equity[0]?.date);
  expect(folds[3]?.test_end).toBe(equity.at(-1)?.date);
  const grown = folds.reduce(
    (value, fold) => value * (1 + (fold.net_return ?? Number.NaN)),
    1_000_000,
  );
  expect(grown).toBeCloseTo(metrics.final_net_value, 2);
  expect(warnings.join(" ")).toMatch(/simulated/);
  expect(meta.synthetic).toBe(true);
  // Today is not finished, so it is not part of the test.
  expect(equity.at(-1)?.date).toBe("2026-12-21");
});

it("tests each company once, and charges a BSE listing BSE's fee", async () => {
  const api = testApi();
  const nse = (await api.listInstruments()).instruments
    .filter(({ exchange }) => exchange === "NSE")
    .map(({ symbol }) => symbol);
  const run = async (symbols: string[] | null) =>
    (await runBacktest(api, spec({ strategy: "equal_weight", symbols }))).report;
  expect((await run(null)).equity).toEqual((await run(nse)).equity);
  const { costs } = await run(["BSE:TCS"]);
  // STT is 0.1% on both sides, so the two costs are in the ratio of their rates.
  expect(costs.exchange / costs.stt).toBeCloseTo(0.0375, 8);
});

it("gives the same answer twice, and lets other work run in between", async () => {
  const api = testApi();
  let turns = 0;
  const timer = setInterval(() => (turns += 1), 0);
  const first = await runBacktest(api, spec({ rebalance_days: 1 }));
  clearInterval(timer);
  expect(turns).toBeGreaterThan(0);
  expect((await runBacktest(api, spec({ rebalance_days: 1 }))).report).toEqual(first.report);
});

it("keeps to the dates and explains a late start", async () => {
  const api = testApi();
  const dates = { start: "2025-06-02", end: "2026-01-30" };
  const { report } = await runBacktest(api, spec(dates));
  expect(report.equity[0]?.date).toBe("2025-06-02");
  expect(report.equity.at(-1)?.date).toBe("2026-01-30");
  const early = await runBacktest(api, spec({ start: "2010-01-01" }));
  expect(early.report.warnings.join(" ")).toMatch(/first day with enough history/);
});

const checking = (changes: Partial<BacktestSpec>) => () => checkSpec(spec(changes), () => true);

it("accepts what the form is told it may send, and nothing beyond", async () => {
  const { numbers } = await testApi().getBacktestRules();
  for (const field of BACKTEST_NUMBERS) {
    const { min, max } = numbers[field];
    expect(checking({ [field]: min })).not.toThrow();
    expect(checking({ [field]: max })).not.toThrow();
    expect(checking({ [field]: min - 1 })).toThrow();
    // There is no most for the capital here, only a sensible one for the form.
    if (field !== "initial_capital") expect(checking({ [field]: max + 1 })).toThrow();
  }
});

it.each([
  [{ symbols: ["NOPE"] }, /NOPE/],
  [{ symbols: [] }, /at least one/],
  [{ lookback: 0 }, /Lookback/],
  [{ top_n: 0 }, /at least one/],
  [{ rebalance_days: 0.5 }, /Rebalance/],
  [{ initial_capital: -1 }, /10,000/],
  [{ slippage_bps: Number.NaN }, /Slippage/],
  [{ start: "soon" }, /Dates/],
  [{ start: "2026-02-01", end: "2026-01-01" }, /before the end/],
  [{ start: "2026-12-01" }, /trading days/],
  [{ start: "2030-01-01" }, /trading days/],
] as [Partial<BacktestSpec>, RegExp][])("refuses %o", async (changes, message) => {
  await expect(runBacktest(testApi(), spec(changes))).rejects.toMatchObject({
    code: "invalid_backtest",
    message: expect.stringMatching(message),
  });
});

it("keeps the latest runs over a reload, up to a limit", async () => {
  const api = testApi({ storage: localStorage });
  let last = "";
  for (let i = 0; i < 14; i++) last = (await runBacktest(api, spec({ top_n: i + 1 }))).id;
  const runs = await testApi({ storage: localStorage }).listBacktests();
  expect(runs).toHaveLength(12);
  expect(runs[0]).toMatchObject({ id: last, strategy: "momentum", synthetic: true });
  const again = testApi({ storage: localStorage });
  expect(await again.getBacktest(last)).toEqual(await api.getBacktest(last));
  await expect(api.getBacktest("gone")).rejects.toMatchObject({ code: "backtest_not_found" });
});

it("measures growth and falls", () => {
  expect(
    cagr(
      Array.from({ length: 252 }, () => 110),
      100,
    ),
  ).toBeCloseTo(0.1, 10);
  expect(maxDrawdown([110, 88, 120, 90], 100)).toBeCloseTo(-0.25, 10);
});
