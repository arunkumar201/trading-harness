import { ApiError, type CallOptions, type HarnessApi } from "../client";
import { SampleAudit } from "./account/audit";
import { OrderDrafts } from "./account/drafts";
import { openAccount } from "./account/opening";
import { PaperAccount } from "./account/paper-account";
import { isAccountState, type AccountState } from "./account/state";
import { wait } from "./async";
import { SampleBrokers } from "./brokers";
import { SampleAssistantSettings } from "./assistant-settings";
import { SampleMcpKeys } from "./mcp-keys";
import { runBacktest } from "./backtest/run";
import { BacktestRuns } from "./backtest/runs";
import { SAMPLE_RULES } from "./backtest/spec";
import type { ChatBackend } from "./chat/answers";
import { SampleFiles } from "./chat/attachments";
import { Conversations } from "./chat/conversations";
import { streamChat } from "./chat/stream";
import { sampleAnnouncementFeed, sampleAnnouncements } from "./announcements";
import { sampleEvents } from "./events";
import { sampleImpacts } from "./impacts";
import { sampleForecasts } from "./forecasts";
import { SampleGoals } from "./goals";
import { SampleLayouts } from "./layouts";
import { sampleIdeas, sampleLeadRecord, sampleLeads, sampleRuleTest } from "./leads";
import { sampleLookup, sampleSearch } from "./listings";
import { sampleMacroDetail, sampleMacroList } from "./macro";
import { barsFor } from "./market/bars";
import { SampleMarket } from "./market/market";
import { MarketViews } from "./market/views";
import { sampleMeta } from "./meta";
import { SAMPLE_SERVICES, sampleStatus } from "./services";
import { browserStorage, JsonStore } from "./storage";
import { sampleTimeline } from "./timeline";
import { sampleTools } from "./tools";
import { SampleAnalysis } from "./tools/analysis";
import { SampleMonitoring } from "./tools/monitoring";
import { SampleResearch } from "./tools/research";

export interface SampleApiOptions {
  /** The same seed always gives the same price history. */
  seed?: number;
  now?: () => number;
  /** Time between price changes. */
  tickMs?: number;
  /** Where the account, chats and backtests are kept. Null keeps them for this visit only. */
  storage?: Storage | null;
  /** How long each answer takes, to look like a network. */
  latencyMs?: number;
}

const noAccount = () =>
  Promise.reject(
    new ApiError("unsupported", "The sample runs in this browser and has no accounts."),
  );
const noAdmin = () =>
  Promise.reject(new ApiError("unsupported", "The sample has no users and its limits are fixed."));

const noPlans = () =>
  Promise.reject(
    new ApiError("unsupported", "The sample runs in this browser and has no plans or limits."),
  );

const DEFAULT_SEED = 2026;
const MAX_PIECE_MS = 25;

/** A whole backend in the browser: a simulated market, a paper account, backtests and commands. */
export function createSampleApi(options: SampleApiOptions = {}): HarnessApi {
  const { seed = DEFAULT_SEED, now = Date.now, tickMs = 250, latencyMs = 80 } = options;
  const storage = options.storage === undefined ? browserStorage() : options.storage;
  let started: World | null = null;
  // Building three years of prices takes a moment, so it waits until something needs them.
  const world = () => (started ??= createWorld(seed, now, tickMs, storage));

  /** Every answer is late by the same delay, can be stopped, and sees prices as of now. */
  async function respond<T>(
    work: (world: World) => T | Promise<T>,
    signal?: AbortSignal,
  ): Promise<T> {
    await wait(latencyMs, signal);
    const current = world();
    current.market.sync();
    return work(current);
  }
  const read =
    <T>(work: (world: World) => T) =>
    ({ signal }: CallOptions = {}) =>
      respond(work, signal);

  let goals: SampleGoals | null = null;
  const files = new SampleFiles();
  const chatBackend = (): ChatBackend => ({
    ...api,
    draftOrder: (order) => respond(({ drafts }) => drafts.create(order)),
  });
  const withGoals = <T>(work: (goals: SampleGoals) => T | Promise<T>, signal?: AbortSignal) =>
    respond(() => work((goals ??= new SampleGoals(storage, now, chatBackend()))), signal);

  const api: HarnessApi = {
    kind: "sample",
    getServices: read(() => structuredClone(SAMPLE_SERVICES)),
    getStatus: read(({ market }) => sampleStatus(market.session, now())),
    // One person tries the sample, in one browser, and nothing has to be set up for it.
    getGuide: async () => ({ hidden: true, workspace: [], you: [] }),
    hideGuide: async (hidden) => ({ hidden, workspace: [], you: [] }),
    runTool: (name, args, { signal } = {}) => respond(({ runTool }) => runTool(name, args), signal),

    getResearchOptions: read(({ research }) => research.options()),
    streamResearch: (id, { signal } = {}) => world().research.follow(id, signal),

    listInstruments: read(({ market }) => ({
      instruments: market.instruments.map(({ symbol, name, sector, exchange, isin }) => ({
        symbol,
        name,
        sector,
        exchange,
        isin,
      })),
      meta: sampleMeta(market.session),
    })),
    searchListings: (query, { signal, limit } = {}) =>
      respond(({ market }) => sampleSearch(market, query, limit), signal),
    getListings: (symbols, { signal } = {}) =>
      respond(({ market }) => sampleLookup(market, symbols), signal),
    // India alone, so nobody has to be told which market is on screen.
    getMarkets: async () => [],
    getOverview: read(({ views }) => views.overview()),
    getRegime: read(({ views }) => views.regime()),
    getScreener: read(({ views }) => views.screener()),
    getLeads: read(({ market }) => sampleLeads(market)),
    getIdeas: read(({ market }) => sampleIdeas(market)),
    getLeadRecord: read(({ market }) => sampleLeadRecord(market)),
    // No accounts and no mail in the browser, so there is nothing to turn on.
    getLeadMessages: () =>
      Promise.resolve({ on: false, when_empty: false, available: false, email: null, last: null }),
    setLeadMessages: noAccount,
    testLeadRule: (rule) => respond(({ market }) => sampleRuleTest(market, rule)),
    getLeadRuleTest: (id, { signal } = {}) =>
      respond(({ market }) => sampleRuleTest(market, id), signal),
    scanReadings: (query, { signal } = {}) =>
      respond(({ market }) => new SampleAnalysis(market).scan(query), signal),
    getBars: (symbol, timeframe, { signal } = {}) =>
      respond(({ market }) => {
        if (!market.has(symbol)) {
          throw new ApiError("unknown_symbol", `${symbol} is not in the sample market.`, 404);
        }
        const bars = barsFor(market, symbol, timeframe);
        return { symbol, timeframe, bars, meta: sampleMeta(market.session) };
      }, signal),

    streamQuotes: (symbols, { onQuotes, onAlive, onState }) => {
      const { market } = world();
      market.sync();
      const wanted = [...new Set(symbols)].filter((symbol) => market.has(symbol));
      const send = (names: string[]) => {
        if (!names.length) return;
        const quotes = names.map((symbol) => market.quote(symbol));
        onQuotes({ quotes, meta: sampleMeta(market.session) });
      };
      onState("live");
      send(wanted);
      return market.stream((changed) => {
        onAlive?.();
        send(wanted.filter((symbol) => changed.has(symbol)));
      });
    },

    getEvents: (limit, { signal, ...filter } = {}) =>
      respond(({ market }) => sampleEvents(market.session, limit, filter), signal),

    getAnnouncements: (ticker, { signal } = {}) =>
      respond(({ market }) => sampleAnnouncements(market, ticker), signal),
    getAnnouncementFeed: (tickers, { signal } = {}) =>
      respond(({ market }) => sampleAnnouncementFeed(market, tickers), signal),
    getTimeline: (symbol, { signal } = {}) =>
      respond(({ market }) => sampleTimeline(market, symbol), signal),
    getImpacts: (ticker, { signal } = {}) =>
      respond(({ market }) => {
        if (ticker !== null && !market.has(ticker)) {
          throw new ApiError("unknown_symbol", `${ticker} is not in the sample market.`, 404);
        }
        return sampleImpacts(market.session, ticker);
      }, signal),
    getForecastRankings: (horizon, allowExperimental, { signal } = {}) =>
      respond(({ forecasts }) => forecasts.rankings(horizon, allowExperimental), signal),
    getForecasts: (symbol, horizon, { signal } = {}) =>
      respond(({ forecasts }) => forecasts.stock(symbol, horizon), signal),
    getForecastHistory: (symbol, horizon, { signal } = {}) =>
      respond(({ forecasts }) => forecasts.history(symbol, horizon), signal),

    getBacktestRules: read(() => structuredClone(SAMPLE_RULES)),
    startBacktest: (spec, { signal } = {}) =>
      respond(async ({ market, runs }) => {
        const run = runs.add(await runBacktest(market, spec, signal), now());
        return { id: run.id, run };
      }, signal),
    // This backend works a run out while it is asked, so none is ever waiting.
    listBacktestJobs: async () => [],
    cancelBacktest: () =>
      Promise.reject(new ApiError("conflict", "This backtest has already ended.", 409)),
    listBacktests: read(({ runs }) => runs.list()),
    getBacktest: (id, { signal } = {}) => respond(({ runs }) => runs.get(id), signal),

    getAccount: read(({ account }) => account.snapshot()),
    getPerformance: read(({ account, views }) =>
      account.performance(views.overview().index.points),
    ),
    getRisk: read(({ account }) => account.risk()),
    getAudit: (before, { signal, ...filter } = {}) =>
      respond(({ audit }) => audit.page(before, filter), signal),
    getOrders: (cursor, { signal } = {}) =>
      respond(({ account }) => account.orders(cursor), signal),
    placeOrder: (ticket) => respond(({ account }) => account.place(ticket)),
    confirmDraft: (id, draftHash) => respond(({ drafts }) => drafts.confirm(id, draftHash)),
    getDrafts: read(({ drafts }) => ({ drafts: drafts.waiting(), synthetic: true })),
    dismissDraft: (id) => respond(({ drafts }) => drafts.dismiss(id)),
    modifyOrder: (id, change) => respond(({ account }) => account.modify(id, change)),
    cancelOrder: (id) => respond(({ account }) => account.cancel(id)),
    setKillSwitch: (engaged, reason) =>
      respond(({ account }) => account.setKillSwitch(engaged, reason)),
    setTradingState: (state, reason) =>
      respond(({ account }) => account.setTradingState(state, reason)),

    listLayouts: read(({ layouts }) => layouts.list()),
    saveLayout: (layout) => respond(({ layouts }) => layouts.save(layout)),
    deleteLayout: (name) => respond(({ layouts }) => layouts.remove(name)),
    // The browser that holds the sample keeps the watchlist too, so there is no other place for it.
    getWatchlist: async () => ({ symbols: null, version: 0 }),
    saveWatchlist: async (symbols, version) => ({ symbols: [...symbols], version: version + 1 }),
    getWorkspace: async () => ({ workspace: null, version: 0 }),
    saveWorkspace: async (workspace, version) => ({ workspace, version: version + 1 }),

    streamChat: (request, { signal } = {}) =>
      streamChat(
        {
          api: chatBackend(),
          conversations: world().conversations,
          files,
          pieceMs: Math.min(latencyMs, MAX_PIECE_MS),
        },
        request,
        signal,
      ),
    uploadAttachment: (file, { signal } = {}) => respond(() => files.add(file), signal),
    removeAttachment: (id) => respond(() => files.remove(id)),
    attachmentUrl: (id) => files.url(id),
    listConversations: ({ signal, search = "" } = {}) =>
      respond(({ conversations }) => conversations.list(search), signal),
    renameConversation: (id, title) =>
      respond(({ conversations }) => conversations.rename(id, title)),
    deleteConversation: (id) => respond(({ conversations }) => conversations.remove(id)),
    getConversation: (id, { signal } = {}) =>
      respond(({ conversations }) => conversations.get(id), signal),

    listGoals: ({ signal } = {}) => withGoals((goals) => goals.list(), signal),
    createGoal: (goal) => withGoals((goals) => goals.create(goal)),
    updateGoal: (id, goal) => withGoals((goals) => goals.update(id, goal)),
    pauseGoal: (id, paused) => withGoals((goals) => goals.pause(id, paused)),
    deleteGoal: (id) => withGoals((goals) => goals.remove(id)),
    runGoal: (id) => withGoals((goals) => goals.run(id)),
    listGoalRuns: (id, { signal } = {}) => withGoals((goals) => goals.runs(id), signal),
    getGoalReport: (id, run, { signal } = {}) => withGoals((goals) => goals.get(id, run), signal),

    // The sample lives in this browser, so there is nobody to keep out.
    getSession: async () => ({
      required: false,
      authenticated: false,
      role: "admin",
      name: null,
    }),
    signIn: () => respond(() => undefined),
    signInWithCode: () => respond(() => undefined),
    getSignInWays: () => respond(() => ({ forgot_password: false, company: null })),
    forgotPassword: noAccount,
    startCompanySignIn: noAccount,
    finishCompanySignIn: noAccount,
    signOut: () => respond(() => undefined),
    getOwnAccount: noAccount,
    changePassword: noAccount,
    listOwnSessions: noAccount,
    endSession: noAccount,
    endOtherSessions: noAccount,
    beginTwoStep: noAccount,
    confirmTwoStep: noAccount,
    endTwoStep: noAccount,
    newRecoveryCodes: noAccount,
    exportOwnData: noAccount,
    closeAccount: noAccount,
    exportOrganisation: noAccount,
    listPermissions: noAccount,
    listUsers: noAdmin,
    addUser: noAdmin,
    changeUser: noAdmin,
    removeUser: noAdmin,
    signOutUser: noAdmin,
    resetTwoStep: noAdmin,
    getPlatformHealth: noAdmin,
    listJobs: noAdmin,
    retryJob: noAdmin,
    cancelJob: noAdmin,
    getPlatformEvents: noAdmin,
    getBackups: noAdmin,
    listInvitations: noAdmin,
    invite: noAdmin,
    makePasswordLink: noAdmin,
    withdrawInvitation: noAdmin,
    lookAtLink: noAdmin,
    acceptLink: noAdmin,
    getCompanyLogin: noAdmin,
    setCompanyLogin: noAdmin,
    removeCompanyLogin: noAdmin,
    getCompanySettings: noAdmin,
    setCompanySettings: noAdmin,
    getUsShares: noAdmin,
    setUsShares: noAdmin,
    listOrganisations: noAdmin,
    addOrganisation: noAdmin,
    changeOrganisation: noAdmin,
    inviteAdmin: noAdmin,
    listPlatformActivity: noAdmin,
    getCustomerPlan: noAdmin,
    setCustomerPlan: noAdmin,
    listAlertTargets: noAdmin,
    setAlertEmail: noAdmin,
    confirmAlertEmail: noAdmin,
    setAlertWebhook: noAdmin,
    setAlertTelegram: noAdmin,
    switchAlertTarget: noAdmin,
    removeAlertTarget: noAdmin,
    testAlertTarget: noAdmin,
    listBrokers: read(({ brokers }) => brokers.list()),
    connectBroker: (id) => respond(({ brokers }) => brokers.connect(id)),
    finishBrokerLogin: (id, login) => respond(({ brokers }) => brokers.finish(id, login)),
    disconnectBroker: (id) => respond(({ brokers }) => brokers.disconnect(id)),
    getBrokerPortfolio: (id, { signal } = {}) =>
      respond(({ brokers }) => brokers.portfolio(id), signal),
    getAssistantSettings: read(({ assistant }) => assistant.get()),
    saveAssistantSettings: (wishes) => respond(({ assistant }) => assistant.save(wishes)),
    getAssistantTools: read(({ assistant }) => assistant.tools()),
    switchAssistantTool: (name, on) => respond(({ assistant }) => assistant.switch(name, on)),
    getAssistantSkills: read(({ assistant }) => assistant.skills()),
    saveAssistantSkill: (id, draft) => respond(({ assistant }) => assistant.saveSkill(id, draft)),
    removeAssistantSkill: (id) => respond(({ assistant }) => assistant.removeSkill(id)),
    getAssistantMemory: read(({ assistant }) => assistant.memory()),
    saveAssistantFact: (fact) => respond(({ assistant }) => assistant.saveFact(fact)),
    removeAssistantFact: (id) => respond(({ assistant }) => assistant.removeFact(id)),
    listMcpKeys: read(({ mcpKeys }) => mcpKeys.list()),
    createMcpKey: (name) => respond(({ mcpKeys }) => mcpKeys.create(name)),
    removeMcpKey: (id) => respond(({ mcpKeys }) => mcpKeys.remove(id)),
    getBilling: noPlans,
    changePlan: noPlans,
    getLimits: noAdmin,
    setLimits: noAdmin,
    resetAccount: noAdmin,
    getMacroSeries: read(() => sampleMacroList(now())),
    getMacroDetail: (id, days, { signal } = {}) =>
      respond(() => {
        const found = sampleMacroDetail(id, days, now());
        if (!found) throw new ApiError("not_found", "There is no such macro series.", 404);
        return found;
      }, signal),
    getDailySources: read(() => []),
    listBackfills: read(() => []),
    startBackfill: noAdmin,
    cancelBackfill: noAdmin,
    // Its headlines are among the samples. Add an integration here once the sample has data for it.
    getIntegrations: read(() => [
      { id: "live_analysis", title: "Live analysis", on: true, state: "live" },
      { id: "worldmonitor", title: "WorldMonitor", on: true, state: "live" },
      { id: "openbb", title: "OpenBB macro data", on: true, state: "live" },
      { id: "ai_research", title: "AI research", on: true, state: "degraded" },
    ]),
    getAiUsage: noAdmin,
    // The factor lab is off here: it needs the backend's worker.
    getFactors: noAdmin,
    listFactorRuns: noAdmin,
    getFactorRun: noAdmin,
    startFactorRun: noAdmin,
    cancelFactorRun: noAdmin,
    listIntegrations: noAdmin,
    changeIntegration: noAdmin,
    testIntegration: noAdmin,
    listModels: noAdmin,
    getModel: noAdmin,
    trainModel: noAdmin,
    cancelTraining: noAdmin,
    moveModel: noAdmin,
    listExperiments: noAdmin,
    getExperiment: noAdmin,
  };
  return api;
}

type World = ReturnType<typeof createWorld>;

function createWorld(seed: number, now: () => number, tickMs: number, storage: Storage | null) {
  const market = new SampleMarket({ seed, now, tickMs });
  const store = new JsonStore<AccountState>(
    storage,
    "harness.sample.account",
    1,
    // Another seed is another market, where the saved prices would make no sense.
    (value): value is AccountState =>
      isAccountState(value) &&
      value.seed === seed &&
      [...value.holdings, ...value.orders.filter((order) => order.status === "OPEN")].every(
        ({ symbol }) => market.has(symbol),
      ),
  );
  const state = store.load() ?? openAccount(market, seed);
  const audit = new SampleAudit(storage, now);
  const account = new PaperAccount(market, store, now, state, (...entry) => audit.add(...entry));
  // First in line, so an order that a price fills is filled before anyone sees that price.
  market.onMove(() => account.onPrices());
  const monitoring = new SampleMonitoring(market, storage, now);
  market.onMove(() => monitoring.onPrices());
  const research = new SampleResearch(market, storage, now);
  return {
    market,
    research,
    account,
    audit,
    drafts: new OrderDrafts(account, storage, now),
    views: new MarketViews(market, now),
    forecasts: sampleForecasts(market, seed),
    runTool: sampleTools(monitoring, research),
    runs: new BacktestRuns(storage),
    conversations: new Conversations(storage, now),
    layouts: new SampleLayouts(storage),
    brokers: new SampleBrokers(market, storage, now),
    mcpKeys: new SampleMcpKeys(storage, now),
    assistant: new SampleAssistantSettings(storage),
  };
}
