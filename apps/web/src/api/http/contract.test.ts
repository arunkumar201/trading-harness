import { describe, expect, it } from "vitest";

import type {
  AccountSnapshot,
  BacktestJob,
  BacktestRun,
  Conversation,
  MarketOverview,
} from "../types";
import { formatInr } from "@/lib/format";
import { fakeBackend, json, META } from "./fake-backend";
import { createHttpApi } from "./index";

/** Full answers must come through unchanged: a field missing from a decoder would vanish silently. */

const metrics = {
  net_cagr: 0.1,
  gross_cagr: 0.12,
  net_sharpe: 1,
  net_max_drawdown: -0.2,
  annual_turnover: 3,
  cost_drag: 0.02,
  total_cost_inr: 900,
  final_net_value: 110_000,
};

const run: BacktestRun = {
  id: "r1",
  created_at: "2026-12-21T10:00:00Z",
  report: {
    spec: {
      strategy: "momentum",
      symbols: null,
      start: null,
      end: "2026-12-21",
      lookback: 60,
      top_n: 5,
      rebalance_days: 21,
      initial_capital: 100_000,
      costs: "zerodha",
      slippage_bps: 5,
    },
    metrics,
    costs: {
      brokerage: 1,
      stt: 2,
      exchange: 3,
      sebi: 4,
      gst: 5,
      stamp_duty: 6,
      slippage: 7,
      dp: 8,
    },
    equity: [{ date: "2026-12-21", gross: 1.2, net: 1.1, benchmark: 1 }],
    folds: [
      {
        fold: 1,
        test_start: "2026-01-01",
        test_end: "2026-06-30",
        net_return: 0.1,
        benchmark_return: 0.05,
        net_sharpe: 1,
      },
    ],
    warnings: ["Short history"],
    meta: META,
    engine: "paper",
    strategy_version: 1,
    figures: {
      orders_filled: 78,
      orders_refused: { "Paper trading is stopped.": 212 },
      orders_cancelled: { "Replaced by a newer decision.": 2 },
      stopped_on: "2026-05-27",
    },
    run_card: {
      versions: { data: "d1", code: "c1", limits: "1-l1", charges: "NSE-2024-10-01-r1" },
      commit: null,
      uncommitted: null,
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
  },
};

const account: AccountSnapshot = {
  cash: "1",
  equity: "2",
  starting_cash: "3",
  realised_pnl: "-4",
  unrealised_pnl: "5",
  charges_paid: "6",
  positions: [
    {
      symbol: "TCS",
      quantity: 2,
      average_price: "10",
      last_price: "11",
      market_value: "22",
      unrealised_pnl: "2",
      sellable_quantity: 0,
    },
  ],
  orders: [
    {
      id: "o1",
      symbol: "TCS",
      side: "BUY",
      quantity: 2,
      filled_quantity: 2,
      order_type: "SL",
      price: "10",
      trigger_price: "9",
      status: "COMPLETE",
      average_price: "10",
      charges: "1",
      reason: null,
      placed_at: "2026-12-21T10:00:00Z",
    },
  ],
  limits: { max_order_value: "1", max_position_pct: 2, max_open_positions: 3, max_daily_loss: "4" },
  kill_switch: { engaged: true, reason: "Stop" },
  synthetic: true,
  as_of: "2026-12-21",
};

const conversation: Conversation = {
  id: "c1",
  title: "Hello",
  messages: [
    {
      id: "m1",
      role: "assistant",
      content: "Hi",
      tool_calls: [
        { call_id: "1", name: "news", arguments: { a: 1 }, ok: false, result: null, error: "No" },
      ],
      created_at: "2026-12-21T10:00:00Z",
    },
  ],
};

const mover = { symbol: "TCS", name: "TCS", close: 1, change_pct: 2, spark: [1, 2] };
const overview: MarketOverview = {
  meta: META,
  breadth: { advances: 1, declines: 2, unchanged: 3 },
  sectors: [{ sector: "IT", change_pct: 1, members: 2 }],
  movers: { gainers: [mover], losers: [] },
  index: { name: "Equal weight", points: [{ date: "2026-12-21", value: 100 }] },
};

const apiFor = (answer: unknown) => {
  const { fetch, calls } = fakeBackend(() => json(answer));
  return { api: createHttpApi({ fetch }), calls };
};

describe("answers from the backend", () => {
  it("keeps every field of a backtest", async () => {
    const { api } = apiFor(run);
    expect(await api.startBacktest(run.report.spec)).toEqual({ id: "r1", run });
    expect(await api.getBacktest("r1")).toEqual(run);
    const summary = { id: "r1", created_at: "x", strategy: "momentum", metrics, synthetic: true };
    expect(await apiFor({ runs: [summary] }).api.listBacktests()).toEqual([summary]);
  });

  it("reads runs that are not done, and cancels one", async () => {
    const job: BacktestJob = {
      id: "r2",
      created_at: "2026-12-21T10:00:00Z",
      state: "running",
      strategy: "momentum",
      progress: { done: 10, total: 614 },
      cancel_requested: false,
      error: null,
    };
    const { api, calls } = apiFor({ ...job, report: null, runs: [], jobs: [job] });
    expect(await api.startBacktest(run.report.spec)).toEqual({ id: "r2", run: null });
    expect(await api.listBacktestJobs()).toEqual([job]);
    await api.cancelBacktest("r2");
    expect(calls.at(-1)).toMatchObject({
      method: "POST",
      path: "/api/v1/research/backtests/r2/cancel",
    });
  });

  it("reads the limits of a backtest from the tool's schema", async () => {
    const whole = { type: "integer", minimum: 1, maximum: 9, default: 5 };
    const properties = {
      strategy: { enum: ["momentum", "one_we_dont_know"] },
      costs: { enum: ["zerodha", "zero"] },
      lookback: whole,
      top_n: whole,
      rebalance_days: whole,
      initial_capital: { type: "number", minimum: 10_000, maximum: 1e12, default: 1_000_000 },
      slippage_bps: whole,
    };
    const tools = [
      { name: "other", input_schema: {} },
      { name: "run_backtest", input_schema: { properties } },
    ];
    const { api, calls } = apiFor({ tools });
    const rule = { min: 1, max: 9, whole: true, start: 5 };
    expect(await api.getBacktestRules()).toEqual({
      strategies: ["momentum"],
      costs: ["zerodha", "zero"],
      numbers: {
        lookback: rule,
        top_n: rule,
        rebalance_days: rule,
        initial_capital: { min: 10_000, max: 1e12, whole: false, start: 1_000_000 },
        slippage_bps: rule,
      },
    });
    expect(calls[0]?.path).toBe("/api/v1/tools");
    await expect(apiFor({ tools: [] }).api.getBacktestRules()).rejects.toThrow(/run_backtest/);
  });

  it("reads a backtest where a number can't be worked out", async () => {
    const missing = { ...metrics, net_cagr: null, net_sharpe: null };
    const summary = { id: "r1", created_at: "x", strategy: "momentum", metrics: missing };
    const runs = [{ ...summary, synthetic: true }];
    expect(await apiFor({ runs }).api.listBacktests()).toEqual(runs);
    const { report } = run;
    const folds = report.folds.map((fold) => ({ ...fold, net_return: null, net_sharpe: null }));
    const gap = { date: "2026-12-22", gross: 1.2, net: null, benchmark: 1 };
    const equity = [...report.equity, gap];
    const answer = { ...run, report: { ...report, metrics: missing, folds, equity } };
    expect((await apiFor(answer).api.getBacktest("r1")).report).toEqual({
      ...answer.report,
      equity: report.equity,
    });
  });

  it("reads a quick estimate, which has no orders and no run card", async () => {
    const { strategy_version, figures, run_card, ...quick } = run.report;
    expect([strategy_version, figures, run_card]).not.toContain(undefined);
    const report = { ...quick, engine: "quick" };
    const none = { strategy_version: null, figures: null, run_card: null };
    for (const answer of [report, { ...report, ...none }]) {
      expect((await apiFor({ ...run, report: answer }).api.getBacktest("r1")).report).toEqual({
        ...report,
        ...none,
      });
    }
  });

  it("keeps every field of the account, also after the kill switch", async () => {
    const { api, calls } = apiFor(account);
    expect(await api.getAccount()).toEqual(account);
    expect(await api.setKillSwitch(true, "Stop")).toEqual(account);
    expect(calls[1]).toMatchObject({
      path: "/api/v1/paper/kill-switch",
      body: { engaged: true, reason: "Stop" },
    });
  });

  it("keeps the last digit of a large amount, and refuses money sent as a number", async () => {
    const large = { ...account, cash: "100000000.01", equity: "9007199254740993.01" };
    const read = await apiFor(large).api.getAccount();
    expect(formatInr(read.cash)).toBe("₹10,00,00,000.01");
    expect(formatInr(read.equity)).toBe("₹9,00,71,99,25,47,40,993.01");
    await expect(apiFor({ ...account, cash: 100_000_000.01 }).api.getAccount()).rejects.toThrow(
      /cash/,
    );
  });

  it("keeps every field of conversations, the overview and the services", async () => {
    expect(await apiFor(conversation).api.getConversation("c1")).toEqual(conversation);
    const summary = { id: "c1", title: "Hello", created_at: "x", updated_at: "y" };
    expect(await apiFor({ conversations: [summary] }).api.listConversations()).toEqual([summary]);
    expect(await apiFor(overview).api.getOverview()).toEqual(overview);
    const services = {
      services: [{ name: "n", title: "N", health: "ok", detail: "d", tools: ["t"] }],
      chat: { mode: "commands", model: null },
      live_trading: false,
    };
    expect(await apiFor(services).api.getServices()).toEqual(services);
  });
});
