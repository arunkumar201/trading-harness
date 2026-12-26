import { describe, expect, it } from "vitest";

import type {
  AccountSnapshot,
  AnnouncementFeed,
  AnnouncementsData,
  AuditPage,
  BacktestJob,
  BacktestRun,
  Conversation,
  DailySource,
  EventLink,
  ForecastHistory,
  ForecastModel,
  ForecastRankings,
  ForecastView,
  ImpactsData,
  Layout,
  MarketOverview,
  MarketRegime,
  OrderPage,
  PaperPerformance,
  PlatformPage,
  RiskData,
  StockForecasts,
} from "../types";
import { formatInr } from "@/lib/format";
import { TWO_MARKETS } from "@/test/two-markets";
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
      whole_period: {
        from: "2024-06-28",
        to: "2026-12-21",
        sessions: 613,
        metrics: { annual_return: -0.05, sharpe: null, max_drawdown: -0.27, final_value: 891890 },
      },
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
    trades: [
      {
        symbol: "TCS",
        quantity: 10,
        entry_day: "2026-03-02",
        entry_price: "100.50",
        exit_day: null,
        exit_price: null,
        charges: "1.20",
        net_profit: null,
      },
    ],
    trades_left_out: 4,
    closed_profit: "-12.30",
  },
};

const account: AccountSnapshot = {
  cash: "1",
  equity: "2",
  starting_cash: "3",
  realised_pnl: "-4",
  unrealised_pnl: "5",
  charges_paid: "6",
  balances: [
    {
      currency: "USD",
      cash: "1",
      equity: "2",
      starting_cash: "3",
      realised_pnl: "-4",
      unrealised_pnl: "5",
      charges_paid: "6",
    },
  ],
  total: {
    currency: "INR",
    equity: "86",
    cash: "84",
    holdings: "2",
    rates: [
      {
        currency: "USD",
        rate: "84.2575",
        as_of: "2026-12-21T10:00:00Z",
        source: "Sample rates",
        synthetic: true,
      },
    ],
  },
  positions: [
    {
      symbol: "TCS",
      currency: "INR",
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
      currency: "INR",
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
      placed_at: "2026-12-21T05:00:00Z",
      filled_at: "2026-12-21T10:00:00Z",
      state: "FILLED",
      fills_in: "PRACTICE",
      fills_on: "2026-12-21",
      synthetic: true,
    },
  ],
  limits: {
    max_order_value: "1",
    max_position_pct: 2,
    max_open_positions: 3,
    max_daily_loss: "4",
    tick_size: "0.05",
  },
  trading_state: "HALTED",
  trading_state_reason: "Stop",
  kill_switch: { engaged: true, reason: "Stop" },
  fills_in: "PRACTICE",
  reset_at: "2026-12-20T05:00:00Z",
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
      attachments: [],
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

const forecast: ForecastView = {
  id: "fc_1",
  symbol: "TCS",
  model_id: "m1",
  model_retired: false,
  horizon: 5,
  as_of: "2026-12-21",
  target_day: "2026-12-29",
  made_at: "2026-12-21T13:30:00Z",
  late: false,
  probability: 0.573,
  probability_target: 0.4,
  probability_loss: 0.2,
  target: 0.03,
  loss: 0.03,
  expected_return: 0.02,
  round_trip_cost: 0.002,
  net_expected_return: 0.018,
  reasons: null,
  breaks_at: 106,
  watched: true,
  left_out: null,
  result: "waiting",
  actual_return: null,
  synthetic: true,
};
const model: ForecastModel = {
  id: "m1",
  stage: "active",
  approved: true,
  trained_until: "2026-06-30",
  synthetic: true,
  test: null,
  track_record: {
    finished: 132,
    right: 71,
    right_share: 0.54,
    gain_share: 0.52,
    sessions: 14,
    since: "2026-11-01",
    needed: 100,
    enough: true,
    waiting: 40,
    without_result: 1,
    late: 2,
    calibration: [
      {
        low: 0.5,
        high: 0.6,
        forecasts: 80,
        mean_probability: 0.55,
        gain_share: 0.51,
        gain_low: 0.4,
        gain_high: 0.62,
      },
    ],
  },
};
const stockForecasts: StockForecasts = {
  symbol: "TCS",
  forecasts: [forecast],
  without: [{ model_id: "m2", horizon: 20, as_of: "2026-12-21", made_at: "x", reason: "no trade" }],
  models: [model],
  synthetic: true,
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
    const known = { id: "r1", created_at: "x", strategy: "momentum", engine: "paper" };
    const summary = { ...known, metrics, synthetic: true };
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
    const summary = {
      id: "r1",
      created_at: "x",
      strategy: "momentum",
      engine: "paper",
      metrics: missing,
    };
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
    const { strategy_version, figures, run_card, ...rest } = run.report;
    const { trades, trades_left_out, closed_profit, ...quick } = rest;
    const paperOnly = [strategy_version, figures, run_card, trades, trades_left_out, closed_profit];
    expect(paperOnly).not.toContain(undefined);
    const report = { ...quick, engine: "quick" };
    const none = {
      strategy_version: null,
      figures: null,
      run_card: null,
      trades: null,
      trades_left_out: 0,
      closed_profit: null,
    };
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

  it("asks for the page of orders after a cursor, and keeps every field", async () => {
    const page: OrderPage = { orders: account.orders, next_cursor: "o1" };
    const { api, calls } = apiFor(page);
    expect(await api.getOrders(null)).toEqual(page);
    await api.getOrders("o/1");
    expect(calls.map(({ path }) => path)).toEqual([
      "/api/v1/paper/orders?limit=100",
      "/api/v1/paper/orders?limit=100&cursor=o%2F1",
    ]);
  });

  it("sends a change of the trading state with its reason", async () => {
    const { api, calls } = apiFor(account);
    expect(await api.setTradingState("REDUCING", "Careful")).toEqual(account);
    expect(calls[0]).toMatchObject({
      method: "POST",
      path: "/api/v1/paper/trading-state",
      body: { state: "REDUCING", reason: "Careful" },
    });
  });

  it("keeps every field of the risk limits and the audit log", async () => {
    const use = { unit: "inr", limit: "30000.00", used: "1200.50", used_pct: 4 } as const;
    const risk: RiskData = {
      limits_version: 2,
      limits: [
        { name: "max_daily_loss", ...use, subject: null },
        { name: "max_order_value", ...use, used: null, used_pct: null, subject: "TCS" },
      ],
      exceptions: ["TCS"],
      trading_state: "REDUCING",
      trading_state_reason: "Careful",
      synthetic: true,
      as_of: "2026-12-21",
    };
    expect(await apiFor(risk).api.getRisk()).toEqual(risk);
    const page: AuditPage = {
      entries: [
        {
          seq: 9,
          at: "2026-12-21T10:00:00Z",
          actor: "session:1a2b3c4d/chat",
          action: "order.place",
          reason: "Why",
          limits_version: 2,
          trace_id: "t",
          orders: [{ id: "o", symbol: "TCS", side: "BUY", quantity: 2 }],
          user: "ravi",
          user_change: {
            role_before: "viewer",
            role_after: "trader",
            done: ["new_email", "new_password"],
          },
          integration: "Factor lab",
        },
      ],
      next: 9,
    };
    const { api, calls } = apiFor(page);
    expect(await api.getAudit(null)).toEqual(page);
    await api.getAudit(9);
    await api.getAudit(null, { person: "ra&vi", since: "2026-12-21", until: "" });
    expect(calls.map(({ path }) => path)).toEqual([
      "/api/v1/audit",
      "/api/v1/audit?before=9",
      "/api/v1/audit?person=ra%26vi&since=2026-12-21",
    ]);
  });

  it("keeps the collected prices and what was done to the organisations", async () => {
    const source: DailySource = {
      source: "bse",
      synthetic: false,
      collecting: true,
      on_screen: false,
      last_complete_session: null,
      expected_session: "2026-12-23",
      late: true,
      gap_count: 1,
      gaps: [{ day: "2026-12-23", status: "failed", detail: "No answer." }],
      rows: 0,
      rejected_rows: 3,
      rejected: [{ line: 4, symbol: "TCS", reason: "No price." }],
      updated_at: null,
      problem: null,
    };
    expect(await apiFor({ sources: [source] }).api.getDailySources()).toEqual([source]);
    const page: PlatformPage = {
      entries: [
        {
          seq: 7,
          at: "2026-12-24T05:00:00Z",
          actor: "session:asha:1a2b",
          action: "organisation.add",
          organisation: "beta",
        },
      ],
      next: 7,
    };
    const { api, calls } = apiFor(page);
    expect(await api.listPlatformActivity(null)).toEqual(page);
    await api.listPlatformActivity(7);
    expect(calls.map(({ path }) => path)).toEqual([
      "/api/v1/platform/activity",
      "/api/v1/platform/activity?before=7",
    ]);
  });

  it("keeps every field of the market regime, also while it is unknown", async () => {
    const regime: MarketRegime = {
      state: "volatile",
      index: "Equal-weight universe",
      trend_pct: -3.1,
      volatility_pct: 1.6,
      usual_volatility_pct: 0.8,
      volatility_ratio: 2,
      sessions: 272,
      members: 40,
      meta: META,
    };
    const { api, calls } = apiFor(regime);
    expect(await api.getRegime()).toEqual(regime);
    expect(calls[0]?.path).toBe("/api/v1/market/regime");
    const unknown = { ...regime, state: "unknown", trend_pct: null, volatility_pct: null };
    expect(await apiFor(unknown).api.getRegime()).toEqual(unknown);
    await expect(apiFor({ ...regime, state: "great" }).api.getRegime()).rejects.toThrow(/state/);
  });

  it("keeps every field of the paper performance", async () => {
    const known = { value: 0.05, reason: null };
    const missing = { value: null, reason: "Needs 21 sessions, and there are 2." };
    const performance: PaperPerformance = {
      since: "2026-12-18",
      as_of: "2026-12-21",
      sessions: 2,
      points: [
        { date: "2026-12-18", equity: "100000000.01", benchmark: 100 },
        { date: "2026-12-21", equity: "105000000.00", benchmark: null },
      ],
      total_return: known,
      max_drawdown: known,
      volatility: missing,
      sharpe: missing,
      benchmark: { name: "All", note: "No charges.", total_return: known },
      excess_return: known,
      source: "NSE",
      synthetic: false,
    };
    const { api, calls } = apiFor(performance);
    expect(await api.getPerformance()).toEqual(performance);
    expect(calls[0]?.path).toBe("/api/v1/paper/performance");
  });

  it("keeps every field of announcements and impacts, and asks for one stock", async () => {
    const said: AnnouncementsData = {
      symbol: "M&M",
      announcements: [
        { date: "2026-12-21", category: "Board Meeting", subject: "Results", attachment: null },
      ],
      meta: {
        source: "NSE",
        as_of: "x",
        synthetic: false,
        rejected: 2,
        issues: ["Old"],
        loaded: true,
      },
    };
    const first = apiFor(said);
    expect(await first.api.getAnnouncements("M&M")).toEqual(said);
    expect(first.calls[0]?.path).toBe("/api/v1/market/announcements/M%26M?limit=30");

    const feed: AnnouncementFeed = {
      announcements: said.announcements.map((item) => ({ ...item, symbol: "M&M" })),
      more: true,
      meta: said.meta,
    };
    const several = apiFor(feed);
    expect(await several.api.getAnnouncementFeed(["M&M", "TCS"])).toEqual(feed);
    await several.api.getAnnouncementFeed(null);
    expect(several.calls.map(({ path }) => path)).toEqual([
      "/api/v1/market/announcements?limit=100&symbols=M%26M%2CTCS",
      "/api/v1/market/announcements?limit=100",
    ]);

    const link: EventLink = {
      basis: "rule",
      rule_ids: ["crude-ioc"],
      what: "crude oil up",
      reason: "costs",
      direction: -1,
      strength: "high",
      source: "https://example.com/why",
      stocks: ["IOC"],
      stocks_total: 1,
      stocks_without_prices: ["BPCL"],
    };
    const event = { id: "e", title: "T", source: "S", url: null, country: null, occurred_at: null };
    const impacts: ImpactsData = {
      events: [{ ...event, links: [link] }],
      note: "Not forecasts.",
      meta: { source: "W", as_of: null, synthetic: false, stocks_synthetic: true, detail: "d" },
    };
    const second = apiFor(impacts);
    expect(await second.api.getImpacts(null)).toEqual(impacts);
    await second.api.getImpacts("M&M");
    expect(second.calls.map(({ path }) => path)).toEqual([
      "/api/v1/intelligence/impacts?limit=30",
      "/api/v1/intelligence/impacts?limit=30&symbol=M%26M",
    ]);
    for (const wrong of [{ basis: "model" }, { direction: 2 }]) {
      const answer = { ...impacts, events: [{ ...event, links: [{ ...link, ...wrong }] }] };
      await expect(apiFor(answer).api.getImpacts(null)).rejects.toThrow(/links\[0\]/);
    }
  });

  it("keeps every field of the forecasts and their track record", async () => {
    const { api, calls } = apiFor(stockForecasts);
    expect(await api.getForecasts("BSE:TCS", 5)).toEqual(stockForecasts);
    await api.getForecasts("TCS", null);
    const history: ForecastHistory = {
      symbol: "TCS",
      horizon: 5,
      forecasts: [{ ...forecast, result: "right", actual_return: 0.01, left_out: "low_liquidity" }],
      models: [{ ...model, stage: "retired" }],
      synthetic: true,
    };
    expect(await apiFor(history).api.getForecastHistory("TCS", 5)).toEqual(history);
    const rankings: ForecastRankings = {
      horizon: 5,
      as_of: "2026-12-21",
      model,
      held_back: false,
      nearest: [],
      bearish_tested: true,
      bullish: [{ rank: 1, score: 0.4, forecast }],
      bearish: [],
      considered: 4,
      left_out: { direction_unclear: 3 },
      without_forecast: 2,
      synthetic: true,
    };
    const ranked = apiFor(rankings);
    expect(await ranked.api.getForecastRankings(5, false)).toEqual(rankings);
    expect([...calls, ...ranked.calls].map(({ path }) => path)).toEqual([
      "/api/v1/forecasts/stocks/BSE%3ATCS?horizon=5",
      "/api/v1/forecasts/stocks/TCS",
      "/api/v1/forecasts/rankings?horizon=5&allow_experimental=false",
    ]);
  });

  it("never takes a stage it doesn't know for a model in use", async () => {
    const odd = { ...stockForecasts, models: [{ ...model, stage: "paused" }] };
    expect((await apiFor(odd).api.getForecasts("TCS", 5)).models[0]?.stage).toBe("candidate");
    const lacking = { ...stockForecasts, models: [{ ...model, track_record: null }] };
    await expect(apiFor(lacking).api.getForecasts("TCS", 5)).rejects.toThrow(/track_record/);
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
      services: [{ name: "n", title: "N", health: "ok", detail: "d", tools: ["t"], setup: "s" }],
      chat: { mode: "commands", model: null },
      live_trading: false,
    };
    expect(await apiFor(services).api.getServices()).toEqual(services);
  });
});

it("reads the saved watchlist, and sends the version that was changed", async () => {
  const { api, calls } = apiFor({ symbols: ["NSE:TCS", "BSE:INFY"], version: 3 });
  expect(await api.getWatchlist()).toEqual({ symbols: ["TCS", "BSE:INFY"], version: 3 });
  await api.saveWatchlist(["TCS"], 3);
  expect(calls[1]).toMatchObject({
    method: "POST",
    path: "/api/v1/preferences/watchlist",
    body: { symbols: ["TCS"], version: 3 },
  });
});

describe("goals", () => {
  const goalRun = {
    id: "r1",
    scheduled: true,
    status: "failed",
    error: "It took too long.",
    created_at: "2026-12-22T12:30:00Z",
    finished_at: "2026-12-22T12:32:00Z",
  };
  const goals = {
    goals: [
      {
        id: "g/1",
        text: "Check my watchlist",
        at: "18:00",
        weekdays: [4],
        ends_on: "2027-01-31",
        created_at: "2026-12-21T09:00:00Z",
        state: "active",
        next_run_at: "2026-12-25T12:30:00Z",
        newest_run: goalRun,
      },
    ],
    most_active: 5,
  };

  it("keeps every field", async () => {
    expect(await apiFor(goals).api.listGoals()).toEqual(goals);
    expect(await apiFor({ runs: [goalRun] }).api.listGoalRuns("g1")).toEqual([goalRun]);
    const steps = conversation.messages.flatMap(({ tool_calls }) => tool_calls);
    const report = { ...goalRun, report: "Quiet.", tool_calls: steps };
    expect(steps.length).toBeGreaterThan(0);
    expect(await apiFor(report).api.getGoalReport("g1", "r1")).toEqual(report);
  });

  it("asks at the right addresses", async () => {
    const { api, calls } = apiFor(goals);
    const goal = { text: "Check it", at: "18:00", weekdays: [], ends_on: "2027-01-31" };
    await api.createGoal(goal);
    await api.pauseGoal("g/1", true);
    await api.deleteGoal("g/1");
    expect(calls).toMatchObject([
      { method: "POST", path: "/api/v1/goals", body: goal },
      { method: "PATCH", path: "/api/v1/goals/g%2F1", body: { paused: true } },
      { method: "DELETE", path: "/api/v1/goals/g%2F1" },
    ]);
    const started = apiFor({ runs: [goalRun] });
    await started.api.runGoal("g1");
    expect(started.calls[0]).toMatchObject({ method: "POST", path: "/api/v1/goals/g1/runs" });
  });
});

it("keeps every field of the brokers and of what is held there", async () => {
  const brokers = [
    {
      id: "practice",
      title: "Practice broker (India)",
      sample: true,
      markets: ["NSE"],
      currencies: ["INR"],
      notice: "A pretend broker.",
      state: "login_needed",
      account_label: "PRACTICE",
      connected_at: "2026-12-23T05:00:00Z",
      expires_at: "2026-12-24T00:30:00Z",
    },
  ];
  const listed = apiFor({ brokers });
  expect(await listed.api.listBrokers()).toEqual(brokers);
  await listed.api.finishBrokerLogin("practice", { state: "s1", code: "practice" });
  await listed.api.disconnectBroker("practice");
  expect(listed.calls.slice(1)).toMatchObject([
    {
      method: "POST",
      path: "/api/v1/brokers/practice/callback",
      body: { state: "s1", code: "practice" },
    },
    { method: "DELETE", path: "/api/v1/brokers/practice" },
  ]);
  const login = { state: "s1", login_url: null };
  expect(await apiFor(login).api.connectBroker("practice")).toEqual(login);
  const portfolio = {
    holdings: [
      {
        symbol: "EURINR",
        market: "NSE",
        asset_type: "currency_future",
        currency: "INR",
        quantity: "-1",
        multiplier: 1000,
        average_price: "92.1000",
        last_price: "91.6500",
        value: "-91650.00",
        profit: "450.00",
      },
    ],
    cash: [{ currency: "USD", amount: "0.00" }],
    as_of: "2026-12-21",
  };
  expect(await apiFor(portfolio).api.getBrokerPortfolio("practice")).toEqual(portfolio);
  const unknown = { ...portfolio, cash: [{ currency: "dollars", amount: "1" }] };
  await expect(apiFor(unknown).api.getBrokerPortfolio("practice")).rejects.toThrow();
});

it("keeps every field of the keys for an assistant", async () => {
  const key = {
    id: "k1",
    name: "Laptop",
    created_at: "2026-12-23T05:00:00Z",
    expires_at: "2027-03-23T05:00:00Z",
    last_used_at: null,
  };
  const keys = { path: "/api/v1/mcp", keys: [key] };
  const { api, calls } = apiFor(keys);
  expect(await api.listMcpKeys()).toEqual(keys);
  expect(await api.removeMcpKey("k1")).toEqual(keys);
  expect(calls[1]).toMatchObject({ method: "DELETE", path: "/api/v1/mcp-keys/k1" });
  const made = { ...key, path: "/api/v1/mcp", key: "example" };
  const creating = apiFor(made);
  expect(await creating.api.createMcpKey("Laptop")).toEqual(made);
  expect(creating.calls[0]).toMatchObject({ method: "POST", body: { name: "Laptop" } });
});

describe("saved layouts", () => {
  const layout: Layout = {
    version: 1,
    name: "Mine & more",
    panels: ["news"],
    sizes: { centre: { chart: 60, dock: 40 } },
    chart: { timeframe: "1d", style: null, indicators: { rsi: true } },
    sections: { left: ["movers"] },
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

it("keeps every field of the markets, and switches US shares", async () => {
  const { api, calls } = apiFor({ markets: TWO_MARKETS });
  expect(await api.getMarkets()).toEqual(TWO_MARKETS);
  expect(calls.at(-1)?.path).toBe("/api/v1/market/markets");
  const shares = { on: true, available: true, why_not: null };
  const other = apiFor(shares);
  expect(await other.api.getUsShares()).toEqual(shares);
  expect(await other.api.setUsShares(true)).toEqual(shares);
  expect(other.calls.at(-1)).toMatchObject({
    method: "POST",
    path: "/api/v1/company-settings/us-shares",
    body: { on: true },
  });
});

it("sends the dollars of a reset only when there are some, and reads rupees from an older backend", async () => {
  const { balances: _, total: __, ...older } = account;
  const { api, calls } = apiFor({
    ...older,
    positions: older.positions.map(({ currency: ___, ...position }) => position),
  });
  const read = await api.resetAccount("20000", "x");
  expect(calls.at(-1)?.body).toEqual({ starting_cash: "20000", reason: "x" });
  expect(read).toMatchObject({ balances: [], total: null, positions: [{ currency: "INR" }] });
  await api.resetAccount("20000", "x", "0");
  expect(calls.at(-1)?.body).toEqual({
    starting_cash: "20000",
    starting_dollars: "0",
    reason: "x",
  });
});

it("reads a US share from the list of shares", async () => {
  const listing = {
    symbol: "NYSE:HARBYLUX",
    name: "Harbylux Foods",
    exchange: "NYSE",
    isin: null,
    scrip_code: null,
    status: "listed",
    has_prices: true,
    last_price_date: "2026-12-18",
  };
  const directory = { source: null, as_of: null, count: 1, synthetic: true };
  const found = { results: [listing], directory };
  expect(await apiFor(found).api.searchListings("harbylux")).toEqual(found);
  const looked = { listings: [listing], invented: [], directory };
  expect(await apiFor(looked).api.getListings(["NYSE:HARBYLUX"])).toEqual(looked);
});
