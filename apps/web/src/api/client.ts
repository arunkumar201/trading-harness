import type { Scan, ScanQuery } from "./http/analysis-shapes";
import type {
  AssistantMemory,
  AssistantSettings,
  BarCorrection,
  DraftList,
  AssistantSkills,
  SkillDraft,
  AssistantTool,
  AssistantWishes,
  AccountSnapshot,
  AiUsage,
  AlertTarget,
  AnnouncementFeed,
  AnnouncementsData,
  AuditFilter,
  AuditPage,
  Backfill,
  BacktestJob,
  BacktestRules,
  BacktestRun,
  BacktestRunSummary,
  BacktestSpec,
  BacktestStarted,
  BarSeries,
  Broker,
  BrokerLogin,
  BrokerPortfolio,
  Billing,
  ChatAttachment,
  ChatEvent,
  CompanyAnswer,
  CompanyLogin,
  CompanyLoginChange,
  CompanySettings,
  CompanySettingsChange,
  Conversation,
  ConversationSummary,
  Customer,
  CustomerPlan,
  DailySource,
  DownloadedFile,
  EventFilter,
  EventsData,
  ExperimentDetail,
  ExperimentsView,
  FactorList,
  FactorRun,
  FactorRuns,
  FactorSpec,
  FeedState,
  ForecastHistory,
  ForecastRankings,
  GoalList,
  IdeaBriefs,
  LeadRecord,
  LeadMessages,
  LeadMessagesChoice,
  LeadRule,
  LeadRuleTest,
  Leads,
  GoalReport,
  GoalRun,
  GuideData,
  ImpactsData,
  InstrumentList,
  ListingLookup,
  ListingSearch,
  Integration,
  IntegrationChange,
  IntegrationSummary,
  IntegrationTestResult,
  Invitation,
  JobFilter,
  Layout,
  LimitSet,
  MacroDetail,
  MacroList,
  MarketNow,
  MarketOverview,
  MarketRegime,
  ModelDetail,
  ModelsView,
  ModelTraining,
  NewGoal,
  McpKeys,
  NewMcpKey,
  NewLink,
  NewUser,
  Offer,
  Money,
  OrderChange,
  OrderPage,
  OrderTicket,
  OrderView,
  OwnAccount,
  OwnSession,
  PaperPerformance,
  Permission,
  Plan,
  PlatformBackups,
  PlatformEvents,
  PlatformJob,
  PlatformJobs,
  PlatformOverview,
  PlatformPage,
  Quote,
  QuoteBatch,
  ResearchEvent,
  ResearchOptions,
  RiskData,
  Role,
  SavedWatchlist,
  SavedWorkspace,
  ScreenerData,
  ServicesData,
  Session,
  SettingValue,
  SignInWays,
  StageRequest,
  StatusData,
  StockForecasts,
  StockTimeline,
  Timeframe,
  ToolResult,
  TradingState,
  TrainRequest,
  TwoStepSetup,
  UsShares,
  User,
  UserChange,
  WorkspaceState,
} from "./types";

/** Each call can be stopped. A stopped call rejects with an AbortError. */
export interface CallOptions {
  signal?: AbortSignal | undefined;
}

export interface QuoteStreamHandlers {
  onQuotes: (batch: QuoteBatch) => void;
  /** A one-minute bar had closed and has changed since. */
  onCorrected?: (correction: BarCorrection) => void;
  /** The stream shows that it still works, also while no price changes. */
  onAlive?: () => void;
  /** The last closes of shares that have no live price. They say nothing of the stream. */
  onCloses?: (quotes: Quote[]) => void;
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
  /** Each part of the app and the age of its data, in words for a customer. */
  getStatus(options?: CallOptions): Promise<StatusData>;
  /** The first steps, and which of them are done. */
  getGuide(options?: CallOptions): Promise<GuideData>;
  /** Closes the guide for this person on every computer, or brings it back. */
  hideGuide(hidden: boolean): Promise<GuideData>;
  /** Runs one of the tools that `getServices` lists. Status 404 means the backend doesn't have it. */
  runTool(name: string, args: object, options?: CallOptions): Promise<ToolResult>;

  listInstruments(options?: CallOptions): Promise<InstrumentList>;
  /** Every listed share by name, ticker, scrip code or ISIN, the best match first. */
  searchListings(query: string, options?: CallOptions & { limit?: number }): Promise<ListingSearch>;
  /** Exactly these symbols, 100 at most. Unknown ones are left out. */
  getListings(symbols: readonly string[], options?: CallOptions): Promise<ListingLookup>;
  /** The markets that the company has, the Indian ones first. Empty where nobody can tell. */
  getMarkets(options?: CallOptions): Promise<MarketNow[]>;
  getOverview(options?: CallOptions): Promise<MarketOverview>;
  getRegime(options?: CallOptions): Promise<MarketRegime>;
  /** Oldest bar first. Rejects with code "unsupported_timeframe" when the backend has no such bars. */
  getBars(symbol: string, timeframe: Timeframe, options?: CallOptions): Promise<BarSeries>;
  getScreener(options?: CallOptions): Promise<ScreenerData>;
  /** One page of the technical readings. Status 409 while Live analysis is switched off. */
  scanReadings(query: ScanQuery, options?: CallOptions): Promise<Scan>;
  /** Sends a first price for every symbol, then changes, until the returned function is called. */
  streamQuotes(symbols: readonly string[], handlers: QuoteStreamHandlers): () => void;

  /** Newest first. With symbols or a sector, each event's impacts are only those that fit. */
  getEvents(limit: number, options?: CallOptions & EventFilter): Promise<EventsData>;
  /** `ticker` has no exchange in front: these are the company's own words to NSE. */
  getAnnouncements(ticker: string, options?: CallOptions): Promise<AnnouncementsData>;
  /** The newest of several companies in one list. Null `tickers` means every company. */
  getAnnouncementFeed(
    tickers: readonly string[] | null,
    options?: CallOptions,
  ): Promise<AnnouncementFeed>;
  /** What happened to one stock, newest first. A BSE listing is written `BSE:TCS`. */
  getTimeline(symbol: string, options?: CallOptions): Promise<StockTimeline>;
  /** Which stocks the headlines could touch, by rule. A null `ticker` means every stock. */
  getImpacts(ticker: string | null, options?: CallOptions): Promise<ImpactsData>;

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
  /** Resolves at once. A run without a report yet is in `listBacktestJobs` until it is done. */
  /** What research may be started now. */
  getResearchOptions(options?: CallOptions): Promise<ResearchOptions>;
  /** Every step of a run so far, then each new one. Ends when the run does. */
  streamResearch(id: string, options?: CallOptions): AsyncIterable<ResearchEvent>;
  startBacktest(spec: BacktestSpec, options?: CallOptions): Promise<BacktestStarted>;
  /** Runs that wait or run now, and those of the last day that failed or were cancelled. */
  listBacktestJobs(options?: CallOptions): Promise<BacktestJob[]>;
  /** Rejects with status 409 when the run has already ended. */
  cancelBacktest(id: string): Promise<void>;
  /** Finished runs, newest first. */
  listBacktests(options?: CallOptions): Promise<BacktestRunSummary[]>;
  getBacktest(id: string, options?: CallOptions): Promise<BacktestRun>;

  // The factor lab. Each rejects with code "integration_off" while it is off.
  getFactors(options?: CallOptions): Promise<FactorList>;
  /** Your own, newest first and without their results. */
  listFactorRuns(options?: CallOptions): Promise<FactorRuns>;
  getFactorRun(id: string, options?: CallOptions): Promise<FactorRun>;
  startFactorRun(spec: FactorSpec): Promise<FactorRun>;
  cancelFactorRun(id: string): Promise<FactorRun>;

  getAccount(options?: CallOptions): Promise<AccountSnapshot>;
  /** The account at each close, with its return, its risk and a benchmark. */
  getPerformance(options?: CallOptions): Promise<PaperPerformance>;
  /** Every risk limit and how much of it is used now. */
  getRisk(options?: CallOptions): Promise<RiskData>;
  /** What was done, by whom, newest first. `before` is the `next` of the page above, or null. */
  getAudit(before: number | null, options?: CallOptions & AuditFilter): Promise<AuditPage>;
  /**
   * Every order there ever was, newest first. The account carries only the newest ones. `cursor` is the
   * `next_cursor` of the page above, or null.
   */
  getOrders(cursor: string | null, options?: CallOptions): Promise<OrderPage>;
  /** A refused order resolves with status REJECTED and a reason. It does not reject. */
  placeOrder(ticket: OrderTicket): Promise<OrderView>;
  /**
   * Places an order that the chat drafted. Confirming it again gives back the first order. Rejects with
   * status 404 when the draft is not known, 410 when it has expired and 409 `draft_changed` when the hash
   * is not that of the saved order.
   */
  confirmDraft(id: string, draftHash: string): Promise<OrderView>;
  /** Drafts that can still be confirmed, newest first. */
  getDrafts(options?: CallOptions): Promise<DraftList>;
  /** Throws a draft away, so it can't be confirmed from anywhere. */
  dismissDraft(id: string): Promise<void>;
  /**
   * Changes a waiting order in one step. What is left out stays. Rejects with status 409 and the reason
   * when a limit refuses it, and then the order waits on as it was, or when it no longer waits.
   */
  modifyOrder(id: string, change: OrderChange): Promise<OrderView>;
  cancelOrder(id: string): Promise<OrderView>;
  setKillSwitch(engaged: boolean, reason: string): Promise<AccountSnapshot>;
  /** "REDUCING" takes only sells and cancels the waiting buys. Allowing more needs a recent sign-in. */
  setTradingState(state: TradingState, reason: string): Promise<AccountSnapshot>;
  /**
   * Starts the practice account again. The old orders stay in `getOrders`. For an admin. Without
   * `startingDollars` it is the usual sum, where the company has US shares.
   */
  resetAccount(
    startingCash: Money,
    reason: string,
    startingDollars?: Money,
  ): Promise<AccountSnapshot>;

  /** The saved layouts of the person who is signed in, by name. */
  listLayouts(options?: CallOptions): Promise<Layout[]>;
  /** Replaces the layout of the same name. Rejects with status 409 when there is no room. */
  saveLayout(layout: Layout): Promise<Layout>;
  deleteLayout(name: string): Promise<void>;
  /** The watchlist of the person who is signed in, as kept for every computer they use. */
  getWatchlist(options?: CallOptions): Promise<SavedWatchlist>;
  /** Rejects with status 409 when another computer saved one after `version`. */
  saveWatchlist(symbols: readonly string[], version: number): Promise<SavedWatchlist>;
  /** How this person arranged the app, with their other watchlists and saved screens. */
  getWorkspace(options?: CallOptions): Promise<WorkspaceState>;
  /** Rejects with status 409 when another computer saved one after `version`. */
  saveWorkspace(workspace: SavedWorkspace, version: number): Promise<WorkspaceState>;

  streamChat(request: ChatQuestion, options?: CallOptions): AsyncIterable<ChatEvent>;
  /** A file for a question. It waits until a message takes it. */
  uploadAttachment(file: File, options?: CallOptions): Promise<ChatAttachment>;
  removeAttachment(id: string): Promise<void>;
  /** Where the file can be shown from. Null when this backend can't show it. */
  attachmentUrl(id: string): string | null;
  /** Newest first. `search` looks in the names and in what was written. */
  listConversations(options?: CallOptions & { search?: string }): Promise<ConversationSummary[]>;
  renameConversation(id: string, title: string): Promise<ConversationSummary>;
  /** For good. Orders, alerts and runs that came from it stay. */
  deleteConversation(id: string): Promise<void>;
  getConversation(id: string, options?: CallOptions): Promise<Conversation>;

  /** The newest saved list of daily leads. */
  getLeads(options?: CallOptions): Promise<Leads>;
  /** The newest evening brief: the top leads, researched and ranked. */
  getIdeas(options?: CallOptions): Promise<IdeaBriefs>;
  /** Every past lead, newest first, and totals over all of them. */
  getLeadRecord(options?: CallOptions): Promise<LeadRecord>;
  /** Resolves at once. The same prices are tested once, so asking again gives the same test. */
  testLeadRule(rule: LeadRule): Promise<LeadRuleTest>;
  getLeadMessages(options?: CallOptions): Promise<LeadMessages>;
  /** For the person who is signed in, and nobody else. */
  setLeadMessages(choice: LeadMessagesChoice): Promise<LeadMessages>;
  getLeadRuleTest(id: string, options?: CallOptions): Promise<LeadRuleTest>;

  /** What the assistant looks at by itself for this person. Every run of one only reads. */
  listGoals(options?: CallOptions): Promise<GoalList>;
  /** Rejects with status 409 when as many run as one person may have. */
  createGoal(goal: NewGoal): Promise<GoalList>;
  updateGoal(id: string, goal: NewGoal): Promise<GoalList>;
  /** Pauses it, or takes it up again. */
  pauseGoal(id: string, paused: boolean): Promise<GoalList>;
  /** For good, with its reports. */
  deleteGoal(id: string): Promise<GoalList>;
  /** One more run now. Resolves to the runs, with the new one waiting. */
  runGoal(id: string): Promise<GoalRun[]>;
  /** Newest first. */
  listGoalRuns(id: string, options?: CallOptions): Promise<GoalRun[]>;
  getGoalReport(id: string, run: string, options?: CallOptions): Promise<GoalReport>;

  getSession(options?: CallOptions): Promise<Session>;
  /**
   * Trades the password for an httpOnly cookie. Nothing of it is kept where the page can read it.
   * Without a name it is the owner, whose password is in the backend's settings. `organisation` is the
   * end of its sign-in address; without one it is the first.
   */
  signIn(password: string, name?: string, organisation?: string): Promise<SignInAnswer>;
  /** The second step: a code from the authenticator app, or a recovery code. */
  signInWithCode(code: string): Promise<void>;
  getSignInWays(organisation: string | null, options?: CallOptions): Promise<SignInWays>;
  /** Resolves the same whether or not there is such an account. */
  forgotPassword(who: string, organisation: string | null): Promise<void>;
  /** The address of the company's sign-in. `again` asks there who they are, even if they are in. */
  startCompanySignIn(organisation: string | null, again?: boolean): Promise<string>;
  finishCompanySignIn(answer: CompanyAnswer): Promise<SignInAnswer>;
  signOut(): Promise<void>;

  // Your own login. "fresh_login_required" as below, for everything about two-step sign-in.
  getOwnAccount(options?: CallOptions): Promise<OwnAccount>;
  /** Signs you out everywhere else. Rejects with "wrong_password" when `current` isn't right. */
  changePassword(current: string, next: string): Promise<void>;
  listOwnSessions(options?: CallOptions): Promise<OwnSession[]>;
  endSession(id: string): Promise<void>;
  /** All but this one. Resolves to how many ended. */
  endOtherSessions(): Promise<number>;
  beginTwoStep(): Promise<TwoStepSetup>;
  /** Resolves to the recovery codes, which can't be asked for again. */
  confirmTwoStep(code: string): Promise<string[]>;
  endTwoStep(): Promise<void>;
  newRecoveryCodes(): Promise<string[]>;
  /** A ZIP file with everything the backend holds about you, without secrets. */
  exportOwnData(): Promise<DownloadedFile>;
  /** For good. `name` is your own, typed to be sure. The session ends with it. */
  closeAccount(name: string): Promise<void>;
  /** What each role may do. */
  listPermissions(options?: CallOptions): Promise<Permission[]>;

  /** The macro series that an operator chose. Rejects with "integration_off" while OpenBB is off. */
  getMacroSeries(options?: CallOptions): Promise<MacroList>;
  /** One of them over the last `days`, with the stocks that rules link it to. */
  getMacroDetail(id: string, days: number, options?: CallOptions): Promise<MacroDetail>;

  /** The daily prices that the backend collects, and how complete they are. */
  getDailySources(options?: CallOptions): Promise<DailySource[]>;
  listBackfills(options?: CallOptions): Promise<Backfill[]>;
  /** For an operator. Days that are complete are left alone, so asking again is safe. */
  startBackfill(days: Pick<Backfill, "source" | "start" | "end">): Promise<Backfill>;
  cancelBackfill(id: string): Promise<Backfill>;

  /** Which integrations are on, for every role. */
  getIntegrations(options?: CallOptions): Promise<IntegrationSummary[]>;

  // For admins only. A change rejects with code "fresh_login_required" when the sign-in is too old.
  listUsers(options?: CallOptions): Promise<User[]>;
  addUser(user: NewUser): Promise<User>;
  /** A new password signs that person out everywhere. */
  changeUser(name: string, change: UserChange): Promise<User>;
  removeUser(name: string): Promise<void>;
  /** Ends every session of this person. */
  signOutUser(name: string): Promise<void>;
  /** For someone who lost the phone and the recovery codes. */
  resetTwoStep(name: string): Promise<void>;
  /** What the AI models cost the caller's organisation over the last `days`. */
  getAiUsage(days: number, options?: CallOptions): Promise<AiUsage>;

  // From here to `getBackups` for an operator of the server.
  listIntegrations(options?: CallOptions): Promise<Integration[]>;
  /** Rejects with status 409 when someone else changed it since `change.revision`. */
  changeIntegration(id: string, change: IntegrationChange): Promise<Integration>;
  /** Asks the service behind it, with these settings. Saves nothing. */
  testIntegration(
    id: string,
    settings: Record<string, SettingValue>,
  ): Promise<IntegrationTestResult>;
  listModels(options?: CallOptions): Promise<ModelsView>;
  getModel(id: string, options?: CallOptions): Promise<ModelDetail>;
  /** The worker trains it. Ask `listModels` how it goes. */
  trainModel(request: TrainRequest): Promise<ModelTraining>;
  cancelTraining(id: string): Promise<ModelTraining>;
  /** The worker makes the change, so the answer may still have `moving_to`. */
  moveModel(id: string, request: StageRequest): Promise<ModelDetail>;
  listExperiments(options?: CallOptions): Promise<ExperimentsView>;
  getExperiment(id: string, options?: CallOptions): Promise<ExperimentDetail>;
  getPlatformHealth(options?: CallOptions): Promise<PlatformOverview>;
  /** Those that changed last come first. */
  listJobs(filter: JobFilter, options?: CallOptions): Promise<PlatformJobs>;
  /** Runs a failed or cancelled job again. Rejects with status 409 for any other. */
  retryJob(key: string): Promise<PlatformJob>;
  cancelJob(key: string): Promise<PlatformJob>;
  getPlatformEvents(onlyWaiting: boolean, options?: CallOptions): Promise<PlatformEvents>;
  getBackups(options?: CallOptions): Promise<PlatformBackups>;
  /** A ZIP file with what everyone shares, and the activity log. No one's private work is in it. */
  exportOrganisation(): Promise<DownloadedFile>;
  // Links that let one person in. The first four are for an admin.
  listInvitations(options?: CallOptions): Promise<Invitation[]>;
  /** With an address, on a server that sends e-mail, the link goes there and isn't in the answer. */
  invite(role: Role, email?: string): Promise<NewLink>;
  makePasswordLink(name: string): Promise<NewLink>;
  withdrawInvitation(id: string): Promise<void>;
  /** Nobody has to be signed in for these two. The secret is what stands after `#` in the link. */
  lookAtLink(secret: string): Promise<Offer>;
  acceptLink(answer: { secret: string; password: string; name?: string }): Promise<Offer>;

  /** Null settings: the admin hasn't set one up. */
  getCompanyLogin(options?: CallOptions): Promise<CompanyLogin>;
  setCompanyLogin(settings: CompanyLoginChange): Promise<CompanyLogin>;
  removeCompanyLogin(): Promise<void>;
  /** Any role may read them, and only an admin may change them. */
  getCompanySettings(options?: CallOptions): Promise<CompanySettings>;
  setCompanySettings(settings: CompanySettingsChange): Promise<CompanySettings>;
  /** Made-up US shares beside the Indian ones. The same roles as above. */
  getUsShares(options?: CallOptions): Promise<UsShares>;
  /** Rejects with status 409 where the server has none. */
  setUsShares(on: boolean): Promise<UsShares>;

  // For an operator of the server.
  listOrganisations(
    options?: CallOptions,
  ): Promise<{ organisations: Customer[]; why_no_more: string | null }>;
  addOrganisation(organisation: { slug: string; name: string }): Promise<Customer>;
  changeOrganisation(
    slug: string,
    change: { name?: string; suspended?: boolean; closed?: boolean },
  ): Promise<Customer>;
  inviteAdmin(slug: string): Promise<NewLink>;
  /** `before` is the `next` of the page before this one, and null for the newest. */
  listPlatformActivity(before: number | null, options?: CallOptions): Promise<PlatformPage>;
  /** The plan of one customer, and numbers of what it uses. */
  getCustomerPlan(slug: string, options?: CallOptions): Promise<Billing>;
  setCustomerPlan(slug: string, change: CustomerPlan): Promise<Billing>;

  // Where the organisation's alerts go, for an admin. No answer has a secret again.
  listAlertTargets(options?: CallOptions): Promise<AlertTarget[]>;
  /** Mails a code there. The address counts once `confirmAlertEmail` had it. */
  setAlertEmail(address: string): Promise<AlertTarget[]>;
  confirmAlertEmail(code: string): Promise<AlertTarget[]>;
  /** Resolves to the key that signs each message. It can't be read again. */
  setAlertWebhook(url: string): Promise<string>;
  setAlertTelegram(botToken: string, chatId: string): Promise<AlertTarget[]>;
  switchAlertTarget(channel: AlertTarget["channel"], enabled: boolean): Promise<AlertTarget[]>;
  removeAlertTarget(channel: AlertTarget["channel"]): Promise<AlertTarget[]>;
  /** Rejects with the reason when the message did not arrive. */
  testAlertTarget(channel: AlertTarget["channel"]): Promise<void>;

  // The person's own brokers, to read only. Nothing here places an order.
  listBrokers(options?: CallOptions): Promise<Broker[]>;
  /** Begins a login. Rejects with code "fresh_login_required" when the sign-in is too old. */
  connectBroker(broker: string): Promise<BrokerLogin>;
  /** What the login sent back. Status 409 means it ran out or was used. */
  finishBrokerLogin(broker: string, login: { state: string; code: string }): Promise<Broker[]>;
  disconnectBroker(broker: string): Promise<Broker[]>;
  /** Status 409 means today's login has ended. */
  getBrokerPortfolio(broker: string, options?: CallOptions): Promise<BrokerPortfolio>;

  getAssistantSettings(options?: CallOptions): Promise<AssistantSettings>;
  saveAssistantSettings(wishes: AssistantWishes): Promise<AssistantSettings>;
  getAssistantTools(options?: CallOptions): Promise<AssistantTool[]>;
  /** For the person's chats and scheduled runs. */
  switchAssistantTool(name: string, on: boolean): Promise<AssistantTool[]>;

  getAssistantSkills(options?: CallOptions): Promise<AssistantSkills>;
  /** A null id adds one. Rejects with code "conflict" for a taken name or too many. */
  saveAssistantSkill(id: string | null, draft: SkillDraft): Promise<AssistantSkills>;
  removeAssistantSkill(id: string): Promise<AssistantSkills>;

  getAssistantMemory(options?: CallOptions): Promise<AssistantMemory>;
  saveAssistantFact(fact: string): Promise<AssistantMemory>;
  removeAssistantFact(id: string): Promise<AssistantMemory>;

  // Keys for the person's own assistant, which can only read with one.
  listMcpKeys(options?: CallOptions): Promise<McpKeys>;
  /** Rejects with code "fresh_login_required" when the sign-in is too old. */
  createMcpKey(name: string): Promise<NewMcpKey>;
  removeMcpKey(id: string): Promise<McpKeys>;

  /** The customer's plan and what is used of it. */
  getBilling(options?: CallOptions): Promise<Billing>;
  /** The answer still has the old plan while the billing provider has to confirm the change. */
  changePlan(plan: Plan["key"]): Promise<Billing>;
  getLimits(options?: CallOptions): Promise<LimitSet>;
  /** Rejects with status 409 when someone else changed the limits since `limits.version`. */
  setLimits(limits: LimitSet, reason: string): Promise<LimitSet>;
}

/** `code`: the password was right and a code has to follow. Nothing: signed in. */
export type SignInAnswer = "code" | void;

export interface ChatQuestion {
  conversation_id: string | null;
  message: string;
  /** Answers the last question of the chat again, in place of its first answer. */
  retry?: boolean;
  /** The text of the last question, when this message is that question edited. */
  replaces?: string;
  /** Uploaded files that go with the message. */
  attachment_ids?: string[];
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
/** A fresh install, with no daily price stored. Trying again won't help, so offer no button. */
export const isNoPrices = (error: unknown): boolean =>
  error instanceof ApiError && error.code === "no_prices_loaded";

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong here. Try again.";
}
