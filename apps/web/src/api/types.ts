/**
 * The shapes the workspace uses. They follow docs/contract.md at the root of the repository.
 * JSON stays snake_case so a field has one name from the database to the screen.
 */

export type Health = "ok" | "degraded" | "down" | "not_configured";

export interface DataMeta {
  source: string;
  as_of: string | null;
  adjusted: boolean;
  /** True when no real market produced this data. The UI must say so wherever it shows. */
  synthetic: boolean;
  issues: string[];
}

/** Whether this backend asks for a password, and whether this browser has given it. */
export interface Session {
  required: boolean;
  authenticated: boolean;
}

// Market -----------------------------------------------------------------------------------------

export interface Instrument {
  symbol: string;
  name: string;
  sector: string;
  exchange: string;
  isin: string | null;
}

export interface InstrumentList {
  instruments: Instrument[];
  meta: DataMeta;
}

export const TIMEFRAMES = ["1m", "5m", "15m", "1h", "1d", "1w"] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];

export interface Bar {
  /**
   * Start of the bar in Unix seconds. Intraday bars are true instants. Daily and weekly bars are
   * midnight UTC of their calendar day, so format those in UTC.
   */
  time: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
}

export interface BarSeries {
  symbol: string;
  timeframe: Timeframe;
  bars: Bar[];
  meta: DataMeta;
}

export interface Quote {
  symbol: string;
  last: number;
  open: number;
  high: number;
  low: number;
  prev_close: number;
  /** Shares traded so far in the session. */
  volume: number;
  /** When the price was set, in Unix milliseconds. */
  time: number;
  /** True when `last` is a day's close and not a current price. `time` then says which day. */
  is_close?: boolean;
}

export interface QuoteBatch {
  quotes: Quote[];
  meta: DataMeta;
}

export type FeedState = "connecting" | "live" | "delayed" | "offline";

export interface Mover {
  symbol: string;
  name: string;
  close: number;
  change_pct: number;
  spark: number[];
}

export interface MarketOverview {
  meta: DataMeta;
  breadth: { advances: number; declines: number; unchanged: number };
  sectors: { sector: string; change_pct: number; members: number }[];
  movers: { gainers: Mover[]; losers: Mover[] };
  index: { name: string; points: { date: string; value: number }[] };
}

export interface ScreenerRow {
  symbol: string;
  name: string;
  sector: string;
  last: number;
  change_pct: number;
  volume: number;
  rsi_14: number | null;
  sma_50: number | null;
  high_52w: number;
  low_52w: number;
}

export interface ScreenerData {
  rows: ScreenerRow[];
  meta: DataMeta;
}

// News and events --------------------------------------------------------------------------------

export interface WorldEvent {
  id: string;
  title: string;
  category: "news" | "conflict" | "economic" | "disaster" | "cyber" | "other";
  severity: "low" | "medium" | "high" | "unknown";
  country: string | null;
  source: string;
  url: string | null;
  occurred_at: string | null;
}

export interface EventsData {
  events: WorldEvent[];
  meta: { source: string; as_of: string | null; health: Health; detail: string | null };
}

// Services and tools -----------------------------------------------------------------------------

export interface ConnectorStatus {
  name: string;
  title: string;
  health: Health;
  detail: string;
  tools: string[];
}

export interface ServicesData {
  services: ConnectorStatus[];
  chat: { mode: "gemini" | "commands"; model: string | null };
  live_trading: boolean;
}

export interface ToolResult {
  summary: string;
  data: Record<string, unknown>;
  source: string;
  as_of: string | null;
  synthetic: boolean;
}

// Predictions ------------------------------------------------------------------------------------

/** All rates and chances are fractions: 0.05 is 5%. Instrument ids look like NSE:RELIANCE. */
export interface StockForecast {
  forecast_id: string;
  instrument_id: string;
  /** The last session whose prices were used. */
  as_of_session: string;
  /** Made after the fact, so it must not pass for a live forecast. */
  is_backfill: boolean;
  /** `target` and `loss` are both positive: the gain and the fall that count as touched. */
  spec: { horizon: number; target: number; loss: number };
  expected_return: number;
  net_expected_return: number;
  prob_positive: number;
  prob_target: number;
  prob_loss: number;
  round_trip_cost: number;
  model_id: string;
  model_status: "approved" | "experimental";
  data_kind: "real" | "sample";
}

export interface StockForecasts {
  instrument_id: string;
  forecasts: StockForecast[];
}

export interface RankedStock {
  rank: number;
  score: number;
  forecast: StockForecast;
}

/** Either list can be empty. That is a normal answer. */
export interface StockRankings {
  as_of_session: string | null;
  bullish: RankedStock[];
  bearish: RankedStock[];
  considered: number;
  /** How many stocks each limit removed. */
  rejected: Record<string, number>;
  note: string;
  model_status: "approved" | "experimental" | null;
}

// Alerts kept by the backend ---------------------------------------------------------------------

export type AlertTrigger =
  | { kind: "price_level"; side: "above" | "below"; level: number }
  /** `pct` is in percent. No window compares with the close of the day before. */
  | {
      kind: "percent_move";
      direction: "up" | "down" | "either";
      pct: number;
      window_seconds: number | null;
    }
  | { kind: "volume_jump"; multiple: number; interval: string }
  | {
      kind: "indicator";
      indicator: string;
      side: "above" | "below";
      period: number;
      level: number | null;
      interval: string;
    }
  | {
      kind: "event";
      kinds: string[];
      tags: string[];
      keywords: string[];
      min_severity: number;
      verified_only: boolean;
    }
  | { kind: "stale_feed"; seconds: number }
  /** `pct_of_limit` is a percentage of the daily loss limit. */
  | { kind: "daily_loss"; pct_of_limit: number };

export interface ServerAlert {
  id: string;
  /** `done` is an alert that fired and has ended. `archived` is a deleted one. */
  status: "active" | "paused" | "done" | "archived";
  created_at: string;
  name: string;
  /** Null for a daily loss alert, and for a news alert about any stock. */
  instrument_id: string | null;
  trigger: AlertTrigger;
  repeat: "once" | "every";
  expires_at: string | null;
}

/** What this app sends to make an alert. The backend fills in the rest and refuses other fields. */
export interface NewAlert {
  name: string;
  instrument_id: string;
  trigger:
    | { kind: "price_level"; side: "above" | "below"; level: number }
    | { kind: "percent_move"; direction: "up" | "down" | "either"; pct: number };
}

export interface AlertNotification {
  /** Grows with every notification. */
  seq: number;
  id: string;
  /** `title` and `body` can quote outside text, such as a headline. Show them as plain text only. */
  title: string;
  body: string;
  severity: "info" | "warning" | "critical";
  instrument_id: string | null;
  is_sample: boolean;
  created_at: string;
  read_at: string | null;
}

export interface AlertNotifications {
  /** Newest first. */
  notifications: AlertNotification[];
  /** All unread ones, also those that are not in the list. */
  unread: number;
}

// Research ---------------------------------------------------------------------------------------

export const STRATEGIES = ["momentum", "mean_reversion", "equal_weight"] as const;
export type Strategy = (typeof STRATEGIES)[number];

export interface BacktestSpec {
  strategy: Strategy;
  symbols: string[] | null;
  start: string | null;
  end: string | null;
  lookback: number;
  top_n: number;
  rebalance_days: number;
  initial_capital: number;
  costs: string;
  slippage_bps: number;
}

/** Rates are fractions: 0.12 is 12%. Null when it can't be worked out. */
export interface BacktestMetrics {
  net_cagr: number | null;
  gross_cagr: number | null;
  net_sharpe: number | null;
  net_max_drawdown: number | null;
  annual_turnover: number | null;
  cost_drag: number | null;
  total_cost_inr: number | null;
  final_net_value: number | null;
}

export interface CostBreakdown {
  brokerage: number;
  stt: number;
  exchange: number;
  sebi: number;
  gst: number;
  stamp_duty: number;
  slippage: number;
}

export interface EquityPoint {
  date: string;
  gross: number;
  net: number;
  benchmark: number;
}

export interface Fold {
  fold: number;
  test_start: string;
  test_end: string;
  net_return: number | null;
  benchmark_return: number | null;
  net_sharpe: number | null;
}

export interface BacktestReport {
  spec: BacktestSpec;
  metrics: BacktestMetrics;
  costs: CostBreakdown;
  equity: EquityPoint[];
  folds: Fold[];
  warnings: string[];
  meta: DataMeta;
}

export interface BacktestRun {
  id: string;
  created_at: string;
  report: BacktestReport;
}

export interface BacktestRunSummary {
  id: string;
  created_at: string;
  strategy: Strategy;
  metrics: BacktestMetrics;
  synthetic: boolean;
}

// Paper trading ----------------------------------------------------------------------------------

export type Side = "BUY" | "SELL";
export const ORDER_TYPES = ["MARKET", "LIMIT", "SL", "SL-M"] as const;
export type OrderType = (typeof ORDER_TYPES)[number];
export type OrderStatus = "OPEN" | "PARTIAL" | "COMPLETE" | "CANCELLED" | "REJECTED";

export interface OrderTicket {
  symbol: string;
  side: Side;
  quantity: number;
  order_type: OrderType;
  /** Set for LIMIT and SL only. */
  price: number | null;
  /** Set for SL and SL-M only. */
  trigger_price: number | null;
  /** Sending the same id again returns the first order instead of placing another. */
  client_order_id: string;
}

export interface OrderView {
  id: string;
  symbol: string;
  side: Side;
  quantity: number;
  filled_quantity: number;
  order_type: OrderType;
  price: number | null;
  trigger_price: number | null;
  status: OrderStatus;
  average_price: number | null;
  charges: number;
  reason: string | null;
  placed_at: string;
}

/** An order that the chat prepared. It is placed only when a person confirms it, and only once. */
export interface OrderDraft {
  id: string;
  ticket: Omit<OrderTicket, "client_order_id">;
  estimated_value: number | null;
  estimated_charges: number | null;
  expires_at: string;
}

export interface Position {
  symbol: string;
  quantity: number;
  average_price: number;
  last_price: number;
  market_value: number;
  unrealised_pnl: number;
  /** Shares bought today can't be sold until the next session (T+1). */
  sellable_quantity: number;
}

export interface RiskLimits {
  max_order_value: number;
  /** In percent of equity. */
  max_position_pct: number;
  max_open_positions: number;
  max_daily_loss: number;
}

/** `realised_pnl` and `unrealised_pnl` are before charges. */
export interface AccountSnapshot {
  cash: number;
  equity: number;
  starting_cash: number;
  realised_pnl: number;
  unrealised_pnl: number;
  charges_paid: number;
  positions: Position[];
  /** Newest first. */
  orders: OrderView[];
  limits: RiskLimits;
  kill_switch: { engaged: boolean; reason: string | null };
  synthetic: boolean;
  as_of: string | null;
}

// Chat -------------------------------------------------------------------------------------------

export type ChatEvent =
  | { type: "conversation"; id: string }
  | { type: "token"; text: string }
  | { type: "tool_start"; call_id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool_end"; call_id: string; name: string; ok: true; result: ToolResult }
  | { type: "tool_end"; call_id: string; name: string; ok: false; error: string }
  | { type: "done"; message_id: string | null }
  | { type: "error"; message: string };

export interface ChatToolCall {
  call_id: string;
  name: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  result: ToolResult | null;
  error: string | null;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_calls: ChatToolCall[];
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation {
  id: string;
  title: string;
  messages: ChatMessage[];
}
