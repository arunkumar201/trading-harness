import { describe, expect, it } from "vitest";

import type { AccountSnapshot, BacktestRun, Conversation, Layout, MarketOverview } from "../types";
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
    costs: { brokerage: 1, stt: 2, exchange: 3, sebi: 4, gst: 5, stamp_duty: 6, slippage: 7 },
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
    expect(await api.runBacktest(run.report.spec)).toEqual(run);
    expect(await api.getBacktest("r1")).toEqual(run);
    const summary = { id: "r1", created_at: "x", strategy: "momentum", metrics, synthetic: true };
    expect(await apiFor({ runs: [summary] }).api.listBacktests()).toEqual([summary]);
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

describe("saved layouts", () => {
  const layout: Layout = {
    version: 1,
    name: "Mine & more",
    panels: ["news"],
    sizes: { centre: { chart: 60, dock: 40 } },
    chart: { timeframe: "1d", style: null, indicators: { rsi: true } },
  };

  it("leaves out one from a newer version and keeps the rest", async () => {
    const { api, calls } = apiFor({ layouts: [{ ...layout, version: 2 }, layout] });
    expect(await api.listLayouts()).toEqual([layout]);
    expect(calls[0]?.path).toBe("/api/v1/preferences/layouts");
  });

  it("sends a whole layout and deletes one by name", async () => {
    const { api, calls } = apiFor(layout);
    expect(await api.saveLayout(layout)).toEqual(layout);
    expect(calls[0]).toMatchObject({ method: "POST", body: layout });
    await api.deleteLayout(layout.name);
    expect(calls[1]).toMatchObject({
      method: "DELETE",
      path: "/api/v1/preferences/layouts?name=Mine%20%26%20more",
    });
  });
});
