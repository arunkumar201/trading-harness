import type {
  AccountSnapshot,
  AuditPage,
  BacktestRun,
  BacktestRunSummary,
  BacktestRules,
  BacktestSpec,
  BarSeries,
  ChatEvent,
  Conversation,
  ConversationSummary,
  EventsData,
  ForecastHistory,
  ForecastRankings,
  FeedState,
  InstrumentList,
  MarketOverview,
  OrderTicket,
  OrderView,
  QuoteBatch,
  RiskData,
  ScreenerData,
  ServicesData,
  Session,
  StockForecasts,
  Timeframe,
  ToolResult,
} from "./types";

/** Each call can be stopped. A stopped call rejects with an AbortError. */
export interface CallOptions {
  signal?: AbortSignal | undefined;
}

export interface QuoteStreamHandlers {
  onQuotes: (batch: QuoteBatch) => void;
  onState: (state: FeedState, detail?: string) => void;
}

/**
 * Everything the workspace asks of a backend. Panels depend on this and never on HTTP, so a change
 * of contract stays inside one adapter. `api/http` talks to FastAPI, `api/sample` runs in the browser.
 *
 * Every method rejects with an ApiError when it fails.
 */
export interface HarnessApi {
  readonly kind: "api" | "sample";

  getServices(options?: CallOptions): Promise<ServicesData>;
  /** Runs one of the tools that `getServices` lists. Status 404 means the backend doesn't have it. */
  runTool(name: string, args: object, options?: CallOptions): Promise<ToolResult>;

  listInstruments(options?: CallOptions): Promise<InstrumentList>;
  getOverview(options?: CallOptions): Promise<MarketOverview>;
  /** Oldest bar first. Rejects with code "unsupported_timeframe" when the backend has no such bars. */
  getBars(symbol: string, timeframe: Timeframe, options?: CallOptions): Promise<BarSeries>;
  getScreener(options?: CallOptions): Promise<ScreenerData>;
  /** Sends a first price for every symbol, then changes, until the returned function is called. */
  streamQuotes(symbols: readonly string[], handlers: QuoteStreamHandlers): () => void;

  getEvents(limit: number, options?: CallOptions): Promise<EventsData>;

  /** The newest session. Only a model in use is ranked, unless experimental ones are allowed. */
  getForecastRankings(
    horizon: number,
    allowExperimental: boolean,
    options?: CallOptions,
  ): Promise<ForecastRankings>;
  /** The newest forecast, with the track record of its model. A null horizon asks for every one. */
  getForecasts(
    symbol: string,
    horizon: number | null,
    options?: CallOptions,
  ): Promise<StockForecasts>;
  /** Past forecasts for a stock and what followed each. */
  getForecastHistory(
    symbol: string,
    horizon: number,
    options?: CallOptions,
  ): Promise<ForecastHistory>;

  /** What the backtest form may offer: strategies, brokers and the range of each number. */
  getBacktestRules(options?: CallOptions): Promise<BacktestRules>;
  runBacktest(spec: BacktestSpec, options?: CallOptions): Promise<BacktestRun>;
  /** Newest first. */
  listBacktests(options?: CallOptions): Promise<BacktestRunSummary[]>;
  getBacktest(id: string, options?: CallOptions): Promise<BacktestRun>;

  getAccount(options?: CallOptions): Promise<AccountSnapshot>;
  /** Every risk limit and how much of it is used now. */
  getRisk(options?: CallOptions): Promise<RiskData>;
  /** What was done, by whom, newest first. `before` is the `next` of the page above, or null. */
  getAudit(before: number | null, options?: CallOptions): Promise<AuditPage>;
  /** A refused order resolves with status REJECTED and a reason. It does not reject. */
  placeOrder(ticket: OrderTicket): Promise<OrderView>;
  /**
   * Places an order that the chat drafted. Confirming it again gives back the first order. Rejects with
   * status 404 when the draft is not known and 410 when it has expired.
   */
  confirmDraft(id: string): Promise<OrderView>;
  /** Throws a draft away, so it can't be confirmed from anywhere. */
  dismissDraft(id: string): Promise<void>;
  cancelOrder(id: string): Promise<OrderView>;
  setKillSwitch(engaged: boolean, reason: string): Promise<AccountSnapshot>;

  streamChat(
    request: { conversation_id: string | null; message: string },
    options?: CallOptions,
  ): AsyncIterable<ChatEvent>;
  listConversations(options?: CallOptions): Promise<ConversationSummary[]>;
  getConversation(id: string, options?: CallOptions): Promise<Conversation>;

  getSession(options?: CallOptions): Promise<Session>;
  /**
   * Trades the password for an httpOnly cookie. Nothing of it is kept where the page can read it.
   * Without a name it is the owner, whose password is in the backend's settings.
   */
  signIn(password: string, name?: string): Promise<void>;
  signOut(): Promise<void>;
}

export class ApiError extends Error {
  readonly code: string;
  /** The HTTP status, or 0 when no answer came. */
  readonly status: number;

  constructor(code: string, message: string, status = 0) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/** A sentence that is safe to show for any thrown value. */
export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong here. Try again.";
}
