import { act, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type {
  BacktestJob,
  BacktestRun,
  BacktestRunCard,
  BacktestRunSummary,
  BacktestSpec,
  BacktestStarted,
} from "@/api/types";
import { renderPanel, SAMPLE_META } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { BacktestsPanel } from ".";
import { groupReasons } from "./reasons";
import { useComparedRuns } from "./compared-runs";
import { compare, drawdowns } from "./comparison";
import { formValues, toSpec, useChanges, USUAL_RULES, validate } from "./form-state";

const DEFAULTS = formValues({}, USUAL_RULES);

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

/** A run whose orders went through the paper account, as the worker's do. */
function makePaperRun(id: string): BacktestRun {
  const run = makeRun(id);
  Object.assign(run.report, {
    engine: "paper",
    strategy_version: 1,
    figures: {
      orders_filled: 78,
      orders_refused: { "Paper trading is stopped: a loss limit.": 212 },
      orders_cancelled: {
        "The order is worth about ₹203,278.00, over the ₹200,000.00 limit for one order.": 1,
        "The order is worth about ₹200,486.50, over the ₹200,000.00 limit for one order.": 1,
      },
      stopped_on: "2025-05-27",
    },
    run_card: {
      versions: { data: "d1", code: "c1", limits: "1-l1", charges: "NSE-2024-10-01-r1" },
      commit: "test-commit",
      uncommitted: true,
      result_hash: "h1",
      spec: {
        limits: {
          max_order_value: "200000.00",
          max_position_pct: 25,
          max_sector_pct: 50,
          max_open_positions: 10,
          max_daily_loss: "30000.00",
          max_drawdown_pct: 20,
        },
      },
    },
  } satisfies Partial<BacktestRun["report"]>);
  return run;
}

const summary = (id: string): BacktestRunSummary => ({
  id,
  created_at: "2026-12-22T06:00:00Z",
  strategy: "momentum",
  engine: "quick",
  metrics: makeRun(id).report.metrics,
  synthetic: true,
});

beforeEach(() => {
  useChanges.setState({}, true);
  useComparedRuns.setState({ ids: [], open: false });
  useIntents.setState({ backtestId: null });
  usePreferences.setState({ dockTab: "backtests" });
});

it("runs a backtest with the values in the form and shows the result", async () => {
  const startBacktest = vi.fn(async (spec: BacktestSpec) => ({
    id: "new",
    run: makeRun("new", spec),
  }));
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    startBacktest,
  });
  expect(await screen.findByText("No backtest to show")).toBeVisible();
  const lookback = screen.getByLabelText("Lookback, sessions");
  await user.clear(lookback);
  await user.type(lookback, "60");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(startBacktest).toHaveBeenCalledWith({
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
  const legend = within(result.getByRole("figure", { name: "Value of the portfolio over time" }));
  for (const name of ["After costs", "Before costs", "Benchmark"]) {
    expect(legend.getByText(name)).toBeVisible();
  }
});

it("explains a wrong value next to its field and does not run", async () => {
  const startBacktest = vi.fn();
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    startBacktest,
  });
  const held = screen.getByLabelText("Stocks to hold");
  await user.clear(held);
  await user.type(held, "2.5");
  await user.type(screen.getByLabelText("From (optional)"), "2026-01-10");
  await user.type(screen.getByLabelText("To (optional)"), "2026-01-01");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(held).toHaveAccessibleDescription("Enter a whole number from 1 to 200.");
  expect(held).toHaveFocus();
  expect(screen.getByText("Pick a day after the start.")).toBeVisible();
  expect(startBacktest).not.toHaveBeenCalled();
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
    expect(validate({ ...DEFAULTS, ...values }, "2026-12-22", USUAL_RULES)).toEqual({});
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
    startBacktest: () => Promise.reject(new ApiError("no_history", "Not enough price history.")),
  });
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Not enough price history.");
  expect(screen.getByRole("button", { name: "Run backtest" })).toBeEnabled();
});

function Tabs() {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button onClick={() => setOpen(!open)}>Other tab</button>
      {open && <BacktestsPanel />}
    </>
  );
}

it("shows how a run ended when the person looked at another tab meanwhile", async () => {
  let end: { ok: (started: BacktestStarted) => void; fail: (error: Error) => void } | undefined;
  const runs = [summary("old"), summary("older")];
  const { user } = renderPanel(<Tabs />, {
    listBacktests: async () => [...runs],
    getBacktest: async (id) => makeRun(id),
    startBacktest: () => new Promise((ok, fail) => (end = { ok, fail })),
  });
  const other = screen.getByRole("button", { name: "Other tab" });
  const list = await screen.findByRole("list", { name: "Earlier backtests" });
  const rows = within(list).getAllByRole("button");
  await user.click(rows.at(-1) as HTMLElement);

  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  await user.click(other);
  await act(async () => end?.fail(new ApiError("offline", "The backend isn't answering.")));
  await user.click(other);
  expect(screen.getByRole("alert")).toHaveTextContent("The backend isn't answering.");

  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(screen.queryByRole("alert")).toBeNull();
  await user.click(other);
  runs.unshift(summary("new"));
  await act(async () => end?.ok({ id: "new", run: makeRun("new") }));
  await user.click(other);
  expect(await screen.findByRole("row", { name: "Run id new" })).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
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
  await screen.findAllByRole("figure");
  const before = chart.color.mock.calls.length;
  document.documentElement.classList.add("dark");
  await waitFor(() => expect(chart.color.mock.calls.length).toBe(before + 5));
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
  expect(compare({ ...report, equity: inRupees }).benchmarkFinal).toBeCloseTo(1_100_000);
});

it("works out the benchmark's yearly return over the same 252-session year as the run's", () => {
  const { report } = makeRun("a");
  // Two years of sessions, spread over a little more than two calendar years.
  const equity = Array.from({ length: 504 }, (_, i) => {
    const value = 1 + (0.21 * i) / 503;
    const date = new Date(Date.UTC(2024, 0, 1) + i * 1.5 * 86_400_000).toISOString();
    return { date: date.slice(0, 10), gross: value, net: value, benchmark: value };
  });
  expect(compare({ ...report, equity }).benchmarkCagr).toBeCloseTo(0.1, 10);
});

it("puts the warnings before the numbers, and keeps their count in view", async () => {
  const run = makeRun("a");
  run.report.meta = { ...SAMPLE_META, issues: ["INFY has a gap in March."] };
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  const warnings = await screen.findByRole("list", { name: "Warnings" });
  const inOrder = [
    warnings,
    screen.getByText("Yearly return after costs"),
    screen.getByRole("figure", { name: "Value of the portfolio over time" }),
    screen.getByRole("figure", { name: "Fall from the highest value so far" }),
    screen.getByRole("table", { name: "Each test period on its own" }),
    screen.getByRole("table", { name: "Where the costs went" }),
    screen.getByRole("table", { name: "Run card" }),
  ];
  inOrder.reduce((above, below) => {
    expect(above.compareDocumentPosition(below)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    return below;
  });
  await user.click(screen.getByRole("button", { name: "2 warnings" }));
  expect(screen.getByRole("note", { name: "Before you read the numbers" })).toHaveFocus();
});

it("shows every warning without a press, however many there are", async () => {
  const run = makeRun("a");
  run.report.warnings = ["One.", "Two.", "Three.", "Four.", "Five."];
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  const list = within(await screen.findByRole("list", { name: "Warnings" }));
  expect(list.getAllByRole("listitem")).toHaveLength(5);
  expect(list.getByText("Five.")).toBeVisible();
});

it("says in the run card how to run the same test again", async () => {
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => makeRun("a", { costs: "zero", symbols: ["TCS", "INFY"] }),
  });
  const card = within(await screen.findByRole("table", { name: "Run card" }));
  for (const name of [
    "Lookback 126 sessions",
    "Charges No charges",
    "Stocks to pick from INFY, TCS",
    "Dates 20 Dec 2024 to 20 Dec 2026",
    "Run id a",
  ]) {
    expect(card.getByRole("row", { name })).toBeVisible();
  }
  expect(
    card.getByRole("row", { name: /Test data, up to 22 Dec 2026.*sample data/ }),
  ).toBeVisible();
});

it("says how many orders were refused and cancelled, and why", async () => {
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => makePaperRun("a"),
  });
  const table = await screen.findByRole("table", { name: "What happened to the orders" });
  expect(
    within(table)
      .getAllByRole("row")
      .map((row) => row.textContent),
  ).toEqual([
    "OutcomeOrders",
    "Filled78",
    "RefusedPaper trading is stopped: a loss limit.212",
    "CancelledThe order is worth about ₹…, over the ₹200,000.00 limit for one order.2",
  ]);
  expect(screen.getByText("A risk limit stopped trading on 27 May 2025.")).toBeVisible();
  const card = screen.getByRole("table", { name: "Run card" });
  for (const above of [screen.getByRole("table", { name: "Where the costs went" }), table]) {
    expect(above.compareDocumentPosition(card)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  }
});

it("shows the days it traded and the whole period of a run that a limit stopped", async () => {
  const run = makePaperRun("a");
  Object.assign(run.report.metrics, { final_net_value: 1_050_000, net_cagr: 0.05 });
  Object.assign(run.report.figures ?? {}, {
    stopped_on: "2025-12-20",
    whole_period: {
      from: "2024-12-20",
      to: "2026-12-20",
      sessions: 3,
      metrics: { annual_return: 0.1, sharpe: 0.7, max_drawdown: -0.3, final_value: 1_210_000 },
    },
  });
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  for (const name of [
    "While it traded 20 Dec 2024 20 Dec 2025 2 +5.00% -25.00% 0.80 ₹10,50,000",
    "Whole period 20 Dec 2024 20 Dec 2026 3 +10.00% -30.00% 0.70 ₹12,10,000",
  ]) {
    expect(await screen.findByRole("row", { name })).toBeVisible();
  }
  // The benchmark beside the headline is that of the same days, and the curve has every day.
  expect(screen.getByText("Benchmark ₹9,00,000")).toBeVisible();
  expect(compare(run.report).equity.at(-1)).toMatchObject({ date: "2026-12-20", net: 1_210_000 });
});

it("lists the trades newest first and opens one on the chart", async () => {
  const run = makePaperRun("a");
  const trade = {
    symbol: "TCS",
    quantity: 10,
    entry_day: "2026-01-05",
    entry_price: "100.00",
    exit_day: "2026-02-09",
    exit_price: "110.00",
    charges: "5.00",
    net_profit: "95.00",
  };
  const held = {
    ...trade,
    symbol: "BSE:INFY",
    entry_day: "2026-03-02",
    exit_day: null,
    exit_price: null,
    net_profit: null,
  };
  const long = { trades: [trade, held], trades_left_out: 1234, closed_profit: "-4321.50" };
  Object.assign(run.report, long);
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  const table = within(await screen.findByRole("table", { name: /^Trades, newest first/ }));
  const [, first, second] = table.getAllByRole("row");
  expect(first).toHaveTextContent(/INFY BSE.*Still held/);
  expect(second).toHaveTextContent(/TCS.*100\.00.*110\.00.*95/);
  // The sum has cash for part shares too, so it is not called that of the listed trades.
  expect(screen.getByText(/Shares sold made -₹4,321\.50 after costs/)).toHaveTextContent(
    "with any cash for part shares at a split. 1,234 older trades are not in this list, but are in that sum.",
  );

  usePreferences.setState({ symbol: "RELIANCE", timeframe: "5m" });
  await user.click(table.getByRole("button", { name: /^Show the TCS trade of/ }));
  expect(usePreferences.getState()).toMatchObject({ symbol: "TCS", timeframe: "1d" });
  expect(useIntents.getState()).toMatchObject({ chartTrade: trade, panel: { id: "chart" } });
});

it("says why a run has no list of trades", async () => {
  const run = makePaperRun("a");
  const { unmount } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => run,
  });
  expect(await screen.findByText(/did not record its trades/)).toBeVisible();
  unmount();
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("b")],
    getBacktest: async () => makeRun("b"),
  });
  expect(await screen.findByText("A quick estimate keeps no list of trades.")).toBeVisible();
});

it("says that a quick estimate has no orders and no limits", async () => {
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => makeRun("a"),
  });
  expect(await screen.findByText(/A quick estimate sends no orders/)).toBeVisible();
  expect(screen.getByRole("row", { name: /^Risk limits None/ })).toBeVisible();
});

it("says of each run whether the risk limits were applied", async () => {
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [{ ...summary("a"), engine: "paper" }, summary("b")],
    getBacktest: async () => makeRun("b"),
  });
  const list = within(await screen.findByRole("list", { name: "Earlier backtests" }));
  expect(list.getByText("Full test, with risk limits")).toBeVisible();
  expect(list.getByText("Quick estimate, no risk limits")).toBeVisible();
});

it("puts the versions and the limits on the run card", async () => {
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("a")],
    getBacktest: async () => makePaperRun("a"),
  });
  const card = within(await screen.findByRole("table", { name: "Run card" }));
  for (const name of [
    "Strategy Momentum, version 1",
    "Price data version d1",
    "Charges Zerodha, rates NSE-2024-10-01-r1",
    "Risk limits ₹2,00,000 in one order, 25% in one stock, 50% in one sector, 10 stocks at once, " +
      "stops after losing ₹30,000 in a day, or 20% from the peak, version 1-l1",
    "Code version c1, commit test-co with changes",
    "Result hash h1",
  ]) {
    expect(card.getByRole("row", { name })).toBeVisible();
  }
});

it("puts reasons together that differ only in their numbers, most often first", () => {
  expect(
    groupReasons({ "INFY has no price.": 1, "TCS has no price.": 3, "Lost ₹5 of ₹9.": 2 }),
  ).toEqual([
    { text: "TCS has no price.", count: 3 },
    { text: "Lost ₹5 of ₹9.", count: 2 },
    { text: "INFY has no price.", count: 1 },
  ]);
  expect(groupReasons({ "Lost ₹5 of ₹9.": 1, "Lost ₹1,234.5 of ₹9.": 1 })).toEqual([
    { text: "Lost ₹… of ₹9.", count: 2 },
  ]);
});

const compareAll = async (runs: BacktestRun[]) => {
  const view = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => runs.map(({ id }) => summary(id)),
    getBacktest: async (id) => runs.find((run) => run.id === id) ?? makeRun(id),
  });
  const boxes = await screen.findAllByRole("checkbox");
  for (const box of boxes) await view.user.click(box);
  await view.user.click(screen.getByRole("button", { name: `Compare ${runs.length} runs` }));
  await screen.findByRole("table");
  return view;
};

it("compares runs of the same test without a notice", async () => {
  const other = makeRun("b", { lookback: 60 });
  other.report.metrics.net_cagr = 0.2;
  other.report.warnings.push("Few trades.");
  const { user } = await compareAll([makeRun("a"), other]);
  expect(screen.queryByRole("note", { name: "Different tests" })).not.toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Result" })).toHaveFocus();
  expect(
    screen.getByRole("row", { name: /Yearly return after costs \+12.00%.*\+20.00%/ }),
  ).toBeVisible();
  expect(screen.getByRole("row", { name: "Lookback 126 sessions 60 sessions" })).toBeVisible();
  const warnings = within(screen.getByRole("list", { name: "Warnings" }));
  expect(warnings.getByText("All runs:").parentElement).toHaveTextContent(/failed companies/);
  expect(warnings.getByText("Run 2:").parentElement).toHaveTextContent("Few trades.");
  await user.click(screen.getByRole("button", { name: "Back to one run" }));
  expect(await screen.findByRole("table", { name: "Run card" })).toBeVisible();
});

const changed: [string, (run: BacktestRun) => void][] = [
  ["prices", ({ report }) => (report.meta = { ...report.meta, source: "NSE files" })],
  ["prices", ({ report }) => (report.meta = { ...report.meta, as_of: "2026-12-21" })],
  ["prices", ({ report }) => (report.meta = { ...report.meta, synthetic: false })],
  ["stocks to pick from", ({ report }) => (report.spec.symbols = ["TCS"])],
  ["dates", ({ report }) => report.equity.shift()],
  ["charges", ({ report }) => (report.spec.costs = "zero")],
  ["slippage", ({ report }) => (report.spec.slippage_bps = 50)],
  ["starting capital", ({ report }) => (report.spec.initial_capital = 500_000)],
];

it.each(changed)("says so when two runs differ in %s", async (name, change) => {
  const other = makeRun("b");
  change(other);
  await compareAll([makeRun("a"), other]);
  expect(screen.getByRole("note", { name: "Different tests" })).toHaveTextContent(
    `Different: ${name}.`,
  );
  expect(screen.getAllByText("Different")).toHaveLength(1);
});

const cardChanged: [string, (card: BacktestRunCard) => void][] = [
  ["price data version", (card) => (card.versions.data = "d2")],
  ["charges", (card) => (card.versions.charges = "NSE-2026-04-01-r2")],
  ["risk limits", (card) => (card.spec.limits.max_position_pct = 10)],
  // A limit that the row doesn't name.
  ["risk limits", (card) => (card.versions.limits = "1-l2")],
];

it.each(cardChanged)("says so when two run cards differ in %s", async (name, change) => {
  const other = makePaperRun("b");
  if (other.report.run_card) change(other.report.run_card);
  await compareAll([makePaperRun("a"), other]);
  expect(screen.getByRole("note", { name: "Different tests" })).toHaveTextContent(
    `Different: ${name}.`,
  );
  expect(screen.getAllByText("Different")).toHaveLength(1);
});

it("compares two runs on other code without a notice", async () => {
  const other = makePaperRun("b");
  if (other.report.run_card) other.report.run_card.versions.code = "c2";
  await compareAll([makePaperRun("a"), other]);
  expect(screen.queryByRole("note", { name: "Different tests" })).not.toBeInTheDocument();
  expect(screen.getByRole("row", { name: /^Code version c1.* c2/ })).toBeVisible();
});

it("says what differs between a quick estimate and a run on the paper account", async () => {
  await compareAll([makeRun("a"), makePaperRun("b")]);
  // The estimate didn't record its data version, so that one isn't known to differ.
  expect(screen.getByRole("note", { name: "Different tests" })).toHaveTextContent(
    "Different: worked out, charges, risk limits.",
  );
});

it("compares four runs at most, and leaves the comparison for a run that is asked for", async () => {
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => ["a", "b", "c", "d", "e"].map(summary),
    getBacktest: async (id) => makeRun(id),
  });
  const boxes = await screen.findAllByRole("checkbox");
  expect(screen.getByRole("button", { name: "Compare" })).toBeDisabled();
  for (const box of boxes.slice(0, 4)) await user.click(box);
  expect(boxes[4]).toBeDisabled();
  await user.click(screen.getByRole("button", { name: "Compare 4 runs" }));
  expect(await screen.findAllByRole("columnheader", { name: /^Run \d: Momentum/ })).toHaveLength(4);
  act(() => useIntents.getState().openBacktest("a"));
  expect(await screen.findByRole("table", { name: "Run card" })).toBeVisible();
  expect(boxes[0]).toBeChecked();
});

it("builds the form from the limits that the backend gives", async () => {
  const startBacktest = vi.fn(async (spec: BacktestSpec) => ({
    id: "new",
    run: makeRun("new", spec),
  }));
  const { lookback } = USUAL_RULES.numbers;
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    startBacktest,
    getBacktestRules: async () => ({
      strategies: ["mean_reversion"],
      costs: ["dhan", "zero"],
      numbers: { ...USUAL_RULES.numbers, lookback: { ...lookback, max: 90, start: 30 } },
    }),
  });
  const field = screen.getByLabelText("Lookback, sessions");
  await waitFor(() => expect(field).toHaveValue("30"));
  expect(screen.getByRole("combobox", { name: "Strategy" })).toHaveTextContent("Mean reversion");
  expect(screen.getByRole("combobox", { name: "Charges" })).toHaveTextContent("Dhan");
  await user.clear(field);
  await user.type(field, "91");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(field).toHaveAccessibleDescription("Enter a whole number from 2 to 90.");
  await user.clear(field);
  await user.type(field, "45");
  await user.click(screen.getByRole("button", { name: "Run backtest" }));
  expect(startBacktest).toHaveBeenCalledWith(
    expect.objectContaining({ strategy: "mean_reversion", costs: "dhan", lookback: 45 }),
  );
});

it("measures each fall from the highest value before it", () => {
  const falls = drawdowns([100, 80, 120, 90]);
  [0, -0.2, 0, -0.25].forEach((fall, i) => expect(falls[i]).toBeCloseTo(fall, 10));
});

it("shows the newest run, and says so, when the one of a link isn't there", async () => {
  useIntents.setState({ backtestId: "gone" });
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [summary("newest")],
    getBacktest: async (id) => {
      if (id === "gone") throw new ApiError("not_found", "There is no backtest with that id.", 404);
      return makeRun(id);
    },
  });
  const result = within(screen.getByRole("region", { name: "Result" }));
  expect(await result.findByText("+12.00%")).toBeVisible();
  expect(result.getByRole("alert")).toHaveTextContent(
    "There is no backtest with that id. Below is the newest one.",
  );
});

const makeJob = (extra: Partial<BacktestJob> = {}): BacktestJob => ({
  id: "j1",
  created_at: "2026-12-22T06:00:00Z",
  strategy: "momentum",
  state: "running",
  progress: { done: 200, total: 614 },
  cancel_requested: false,
  error: null,
  ...extra,
});

it("shows a run that is still going after a reload, then its result", async () => {
  let jobs = [makeJob()];
  const runs: BacktestRunSummary[] = [summary("old")];
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [...runs],
    listBacktestJobs: async () => jobs,
    getBacktest: async (id) => makeRun(id),
  });
  expect(await screen.findByText("Momentum: running")).toBeVisible();
  expect(screen.getByRole("progressbar", { name: "Sessions done" })).toHaveAttribute(
    "aria-valuenow",
    "200",
  );
  jobs = [];
  runs.unshift(summary("j1"));
  const done = { timeout: 3000 };
  expect(await screen.findByRole("table", { name: "Run card" }, done)).toBeVisible();
  const list = within(await screen.findByRole("list", { name: "Earlier backtests" }));
  await waitFor(() => expect(list.getAllByRole("listitem")).toHaveLength(2));
});

it("doesn't ask for the report of a run that is still going, so a link to it never says it is gone", async () => {
  useIntents.setState({ backtestId: "j1" });
  const runs = [summary("old")];
  let jobs = [makeJob()];
  const getBacktest = vi.fn(async (id: string) => {
    if (id === "j1" && jobs.length) throw new ApiError("not_found", "It has no report.", 404);
    return makeRun(id);
  });
  renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [...runs],
    listBacktestJobs: async () => jobs,
    getBacktest,
  });
  expect(await screen.findByText("Momentum: running")).toBeVisible();
  expect(getBacktest).not.toHaveBeenCalledWith("j1", expect.anything());
  jobs = [];
  runs.unshift(summary("j1"));
  expect(await screen.findByRole("table", { name: "Run card" }, { timeout: 3000 })).toBeVisible();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("queues a run, and cancels it", async () => {
  let jobs: BacktestJob[] = [];
  const cancelBacktest = vi.fn(async () => {
    jobs = [makeJob({ state: "canceled" })];
  });
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    listBacktestJobs: async () => jobs,
    startBacktest: async () => {
      jobs = [makeJob({ state: "queued", progress: { done: 0, total: 614 } })];
      return { id: "j1", run: null };
    },
    cancelBacktest,
  });
  await user.click(await screen.findByRole("button", { name: "Run backtest" }));
  expect(await screen.findByText("Momentum: waiting")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(cancelBacktest).toHaveBeenCalledWith("j1");
  expect(await screen.findByText("Momentum: cancelled")).toBeVisible();
});

it("says why a run in the background failed", async () => {
  const error = "The backtest took longer than 1800 seconds.";
  const { user } = renderPanel(<BacktestsPanel />, {
    listBacktests: async () => [],
    listBacktestJobs: async () => [makeJob({ state: "failed", error })],
  });
  await user.click(await screen.findByRole("button", { name: /Momentum\s*Failed/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent(error);
});
