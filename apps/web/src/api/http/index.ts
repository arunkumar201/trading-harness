import { isIndian } from "@/lib/instrument";
import type { HarnessApi } from "../client";
import type { DownloadedFile, OrderTicket, RequestBody } from "../types";
import {
  endedSessions,
  limitsOf,
  ownAccount,
  ownSessions,
  permissionList,
  recoveryCodes,
  twoStepSetup,
  user,
  userList,
} from "./admin-shapes";
import { scan } from "./analysis-shapes";
import { aiUsage, researchOptions } from "./analyst-shapes";
import { fetchBars } from "./bars";
import { alertTargets, newSigningKey } from "./alert-target-shapes";
import {
  assistantMemory,
  assistantSettings,
  assistantSkills,
  assistantTools,
} from "./assistant-shapes";
import { brokerList, brokerLogin, brokerPortfolio, mcpKeys, newMcpKey } from "./broker-shapes";
import { billing } from "./billing-shapes";
import { streamChat } from "./chat";
import {
  chatAttachment,
  conversation,
  conversationList,
  conversationSummary,
  toolResult,
} from "./chat-shapes";
import { DailyQuotes } from "./daily-quotes";
import { factorList, factorRun, factorRuns } from "./factor-shapes";
import { forecastHistory, forecastRankings, stockForecasts } from "./forecast-shapes";
import { backfill, backfillList, dailySources } from "./data-shapes";
import {
  integration,
  integrationList,
  integrationSummaries,
  testResult,
} from "./integration-shapes";
import { goalList, goalReport, goalRuns } from "./goal-shapes";
import { ideaBriefs, leadRecord, leadRuleTest, leads, leadMessages } from "./lead-shapes";
import { layout, layoutList, savedWatchlist, workspaceState } from "./layout-shapes";
import { listingLookup, listingSearch } from "./listing-shapes";
import { macroDetail, macroList } from "./macro-shapes";
import {
  experimentDetail,
  experimentsView,
  modelDetail,
  modelsView,
  training,
} from "./model-shapes";
import {
  announcementFeed,
  announcementsData,
  eventsData,
  impactsData,
  instrumentList,
  marketOverview,
  marketRegime,
  servicesData,
  stockTimeline,
  marketsNow,
} from "./market-shapes";
import {
  accountSnapshot,
  draftList,
  auditPage,
  orderPage,
  orderView,
  paperPerformance,
  riskData,
} from "./paper-shapes";
import {
  companyLogin,
  companySettings,
  usShares,
  customer,
  customerList,
  invitationList,
  newLink,
  offer,
  platformPage,
} from "./organisation-shapes";
import {
  platformBackups,
  platformEvents,
  platformJob,
  platformJobs,
  platformOverview,
} from "./platform-shapes";
import { guideData, statusData } from "./status-shapes";
import { CloseSubscription, QuoteSubscription } from "./quote-stream";
import {
  backtestJobs,
  backtestRules,
  backtestRun,
  backtestRuns,
  backtestStarted,
} from "./research-shapes";
import { streamResearch } from "./research-stream";
import { fetchScreener } from "./screener";
import {
  finishCompanySignIn,
  getSession,
  getSignInWays,
  signIn,
  signOut,
  startCompanySignIn,
} from "./session";
import { Transport } from "./transport";

const BACKTEST_TIMEOUT_MS = 120_000;
/** The backend asks the service, which may take its time. */
const INTEGRATION_TIMEOUT_MS = 30_000;
/** A download is made while the browser waits, and a long history takes a while. */
const DOWNLOAD_TIMEOUT_MS = 300_000;
const MAX_EVENTS = 100;
const ANNOUNCEMENTS = 30;
const ANNOUNCEMENT_FEED = 100;
const IMPACTS = 30;
/** As many as the account carries, so the second page starts with orders that are new here. */
const ORDERS = 100;

/** A 5 MB file over a slow line. */
const UPLOAD_TIMEOUT_MS = 120_000;

export interface HttpApiOptions {
  /** Empty for the page's own origin, which the session cookie needs. */
  baseUrl?: string;
  fetch?: typeof fetch;
}

/** The backend refuses fields it doesn't know, so send exactly these. */
const orderBody = (ticket: OrderTicket): OrderTicket => ({
  symbol: ticket.symbol,
  side: ticket.side,
  quantity: ticket.quantity,
  order_type: ticket.order_type,
  price: ticket.price,
  trigger_price: ticket.trigger_price,
  client_order_id: ticket.client_order_id,
});

/** The FastAPI backend as a HarnessApi. */
export function createHttpApi(options: HttpApiOptions = {}): HarnessApi {
  const http = new Transport(
    options.baseUrl ?? "",
    options.fetch ?? ((input, init) => globalThis.fetch(input, init)),
  );
  const daily = new DailyQuotes(http);
  const id = encodeURIComponent;
  const TARGETS = "/api/v1/alert-targets";
  const BROKERS = "/api/v1/brokers";
  const US_SHARES = "/api/v1/company-settings/us-shares";
  const SKILLS = "/api/v1/assistant/skills";
  const MEMORY = "/api/v1/assistant/memory";
  const MCP_KEYS = "/api/v1/mcp-keys";

  const download = async (path: string, name: string): Promise<DownloadedFile> => {
    const file = await http.file(path, {
      method: "POST",
      body: {} satisfies RequestBody<"ExportRequest">,
      timeoutMs: DOWNLOAD_TIMEOUT_MS,
    });
    return { ...file, name: file.name || name };
  };

  return {
    kind: "api",

    getServices: ({ signal } = {}) => http.json("/api/v1/services", servicesData, { signal }),
    getStatus: ({ signal } = {}) => http.json("/api/v1/status", statusData, { signal }),
    getGuide: ({ signal } = {}) => http.json("/api/v1/guide", guideData, { signal }),
    hideGuide: (hidden) =>
      http.json("/api/v1/guide", guideData, {
        method: "POST",
        body: { hidden } satisfies RequestBody<"GuideRequest">,
      }),
    runTool: (name, args, { signal } = {}) =>
      http.json(`/api/v1/tools/${id(name)}`, toolResult, {
        method: "POST",
        body: { arguments: { ...args } } satisfies RequestBody<"ToolRunRequest">,
        signal,
      }),

    getResearchOptions: ({ signal } = {}) =>
      http.json("/api/v1/research/options", researchOptions, { signal }),
    streamResearch: (run, { signal } = {}) => streamResearch(http, run, signal),

    getFactors: ({ signal } = {}) => http.json("/api/v1/factors", factorList, { signal }),
    listFactorRuns: ({ signal } = {}) => http.json("/api/v1/factor-runs", factorRuns, { signal }),
    getFactorRun: (run, { signal } = {}) =>
      http.json(`/api/v1/factor-runs/${id(run)}`, factorRun, { signal }),
    startFactorRun: (spec) =>
      http.json("/api/v1/factor-runs", factorRun, {
        method: "POST",
        body: spec satisfies RequestBody<"FactorSpec">,
      }),
    cancelFactorRun: (run) =>
      http.json(`/api/v1/factor-runs/${id(run)}/cancel`, factorRun, { method: "POST" }),

    listInstruments: ({ signal } = {}) =>
      http.json("/api/v1/market/instruments", instrumentList, { signal }),
    searchListings: (query, { signal, limit } = {}) => {
      const asked = new URLSearchParams({ q: query, ...(limit && { limit: String(limit) }) });
      return http.json(`/api/v1/market/search?${asked}`, listingSearch, { signal });
    },
    getListings: (symbols, { signal } = {}) => {
      const asked = new URLSearchParams({ symbols: symbols.join(",") });
      return http.json(`/api/v1/market/listings?${asked}`, listingLookup, { signal });
    },
    getMarkets: async ({ signal } = {}) =>
      (await http.json("/api/v1/market/markets", marketsNow, { signal })).markets,
    getOverview: ({ signal } = {}) =>
      http.json("/api/v1/market/overview", marketOverview, { signal }),
    getRegime: ({ signal } = {}) => http.json("/api/v1/market/regime", marketRegime, { signal }),
    getBars: (symbol, timeframe, call) => fetchBars(http, symbol, timeframe, call),
    getScreener: (call) => fetchScreener(http, call),
    scanReadings: (query, { signal } = {}) => {
      const params = new URLSearchParams();
      for (const [name, value] of Object.entries(query)) {
        if (value !== null && value !== "") params.set(name, `${value}`);
      }
      return http.json(`/api/v1/analysis/scan?${params}`, scan, { signal });
    },
    streamQuotes: (symbols, handlers) => {
      if (!symbols.length) return () => {};
      const abroad = symbols.filter((symbol) => !isIndian(symbol));
      const subscription = new QuoteSubscription(http, daily, symbols.filter(isIndian), handlers);
      const closes = new CloseSubscription(daily, abroad, handlers);
      if (symbols.length > abroad.length) void subscription.start();
      if (abroad.length) void closes.start(symbols.length === abroad.length);
      return () => {
        subscription.stop();
        closes.stop();
      };
    },

    getEvents: (limit, { signal, symbols, sector, category, severity, country } = {}) => {
      const count = Math.min(MAX_EVENTS, Math.max(1, Math.round(limit)));
      const query = new URLSearchParams({ limit: `${count}` });
      for (const [name, value] of Object.entries({ sector, category, severity, country })) {
        if (value !== undefined) query.set(name, value);
      }
      if (symbols) query.set("symbols", symbols.join(","));
      return http.json(`/api/v1/intelligence/events?${query}`, eventsData, { signal });
    },

    getAnnouncements: (ticker, { signal } = {}) =>
      http.json(
        `/api/v1/market/announcements/${id(ticker)}?limit=${ANNOUNCEMENTS}`,
        announcementsData,
        { signal },
      ),
    getAnnouncementFeed: (tickers, { signal } = {}) => {
      const query = new URLSearchParams({ limit: `${ANNOUNCEMENT_FEED}` });
      if (tickers) query.set("symbols", tickers.join(","));
      return http.json(`/api/v1/market/announcements?${query}`, announcementFeed, { signal });
    },
    getTimeline: (symbol, { signal } = {}) =>
      http.json(`/api/v1/market/timeline/${id(symbol)}`, stockTimeline, { signal }),
    getImpacts: (ticker, { signal } = {}) =>
      http.json(
        `/api/v1/intelligence/impacts?limit=${IMPACTS}${ticker === null ? "" : `&symbol=${id(ticker)}`}`,
        impactsData,
        { signal },
      ),
    getForecastRankings: (horizon, allowExperimental, { signal } = {}) =>
      http.json(
        `/api/v1/forecasts/rankings?horizon=${horizon}&allow_experimental=${allowExperimental}`,
        forecastRankings,
        { signal },
      ),
    getForecasts: (symbol, horizon, { signal } = {}) =>
      http.json(
        `/api/v1/forecasts/stocks/${id(symbol)}${horizon === null ? "" : `?horizon=${horizon}`}`,
        stockForecasts,
        { signal },
      ),
    getForecastHistory: (symbol, horizon, { signal } = {}) =>
      http.json(
        `/api/v1/forecasts/stocks/${id(symbol)}/history?horizon=${horizon}`,
        forecastHistory,
        { signal },
      ),

    getBacktestRules: ({ signal } = {}) => http.json("/api/v1/tools", backtestRules, { signal }),
    startBacktest: (spec, { signal } = {}) =>
      http.json("/api/v1/research/backtests", backtestStarted, {
        method: "POST",
        body: spec satisfies RequestBody<"BacktestSpec">,
        signal,
        timeoutMs: BACKTEST_TIMEOUT_MS,
      }),
    listBacktests: async ({ signal } = {}) =>
      (await http.json("/api/v1/research/backtests", backtestRuns, { signal })).runs,
    listBacktestJobs: async ({ signal } = {}) =>
      (await http.json("/api/v1/research/backtests", backtestJobs, { signal })).jobs,
    cancelBacktest: (run) =>
      http.send(`/api/v1/research/backtests/${id(run)}/cancel`, { method: "POST" }),
    getBacktest: (run, { signal } = {}) =>
      http.json(`/api/v1/research/backtests/${id(run)}`, backtestRun, { signal }),

    getAccount: ({ signal } = {}) =>
      http.json("/api/v1/paper/account", accountSnapshot, { signal }),
    getPerformance: ({ signal } = {}) =>
      http.json("/api/v1/paper/performance", paperPerformance, { signal }),
    getRisk: ({ signal } = {}) => http.json("/api/v1/paper/risk", riskData, { signal }),
    getAudit: (before, { signal, person, since, until, kind } = {}) => {
      const asked = { before: before === null ? "" : String(before), person, since, until, kind };
      const query = new URLSearchParams();
      for (const [name, value] of Object.entries(asked)) if (value) query.set(name, value);
      return http.json(`/api/v1/audit${query.size ? `?${query}` : ""}`, auditPage, { signal });
    },
    getOrders: (cursor, { signal } = {}) =>
      http.json(
        `/api/v1/paper/orders?limit=${ORDERS}${cursor === null ? "" : `&cursor=${id(cursor)}`}`,
        orderPage,
        { signal },
      ),
    placeOrder: (ticket) =>
      http.json("/api/v1/paper/orders", orderView, { method: "POST", body: orderBody(ticket) }),
    confirmDraft: (draft, draftHash) =>
      http.json(`/api/v1/paper/drafts/${id(draft)}/confirm`, orderView, {
        method: "POST",
        body: { draft_hash: draftHash },
      }),
    getDrafts: ({ signal } = {}) => http.json("/api/v1/paper/drafts", draftList, { signal }),
    dismissDraft: (draft) => http.send(`/api/v1/paper/drafts/${id(draft)}`, { method: "DELETE" }),
    modifyOrder: (order, change) =>
      http.json(`/api/v1/paper/orders/${id(order)}`, orderView, {
        method: "PATCH",
        body: change satisfies RequestBody<"ModifyOrderRequest">,
      }),
    cancelOrder: (order) =>
      http.json(`/api/v1/paper/orders/${id(order)}`, orderView, { method: "DELETE" }),
    setKillSwitch: (engaged, reason) =>
      http.json("/api/v1/paper/kill-switch", accountSnapshot, {
        method: "POST",
        body: { engaged, reason } satisfies RequestBody<"KillSwitchRequest">,
      }),
    setTradingState: (state, reason) =>
      http.json("/api/v1/paper/trading-state", accountSnapshot, {
        method: "POST",
        body: { state, reason } satisfies RequestBody<"TradingStateRequest">,
      }),
    resetAccount: (startingCash, reason, startingDollars) =>
      http.json("/api/v1/paper/reset", accountSnapshot, {
        method: "POST",
        body: {
          starting_cash: startingCash,
          reason,
          ...(startingDollars !== undefined && { starting_dollars: startingDollars }),
        } satisfies RequestBody<"ResetAccountRequest">,
      }),

    listLayouts: async ({ signal } = {}) =>
      (await http.json("/api/v1/preferences/layouts", layoutList, { signal })).layouts,
    saveLayout: (body) =>
      http.json("/api/v1/preferences/layouts", layout, { method: "POST", body }),
    deleteLayout: (name) =>
      http.send(`/api/v1/preferences/layouts?name=${id(name)}`, { method: "DELETE" }),
    getWatchlist: ({ signal } = {}) =>
      http.json("/api/v1/preferences/watchlist", savedWatchlist, { signal }),
    saveWatchlist: (symbols, version) =>
      http.json("/api/v1/preferences/watchlist", savedWatchlist, {
        method: "POST",
        body: { symbols: [...symbols], version } satisfies RequestBody<"WatchlistRequest">,
      }),
    getWorkspace: ({ signal } = {}) =>
      http.json("/api/v1/preferences/workspace", workspaceState, { signal }),
    saveWorkspace: (workspace, version) =>
      http.json("/api/v1/preferences/workspace", workspaceState, {
        method: "POST",
        body: { workspace, version } satisfies RequestBody<"WorkspaceRequest">,
      }),

    streamChat: (request, call) => streamChat(http, request, call),
    uploadAttachment: (file, { signal } = {}) =>
      http.json(`/api/v1/chat/attachments?name=${encodeURIComponent(file.name)}`, chatAttachment, {
        method: "POST",
        body: file,
        timeoutMs: UPLOAD_TIMEOUT_MS,
        signal,
      }),
    removeAttachment: (file) =>
      http.send(`/api/v1/chat/attachments/${id(file)}`, { method: "DELETE" }),
    attachmentUrl: (file) => http.url(`/api/v1/chat/attachments/${id(file)}`),
    listConversations: async ({ signal, search } = {}) =>
      (
        await http.json(
          `/api/v1/chat/conversations${search ? `?search=${encodeURIComponent(search)}` : ""}`,
          conversationList,
          { signal },
        )
      ).conversations,
    renameConversation: (chat, title) =>
      http.json(`/api/v1/chat/conversations/${id(chat)}`, conversationSummary, {
        method: "PATCH",
        body: { title } satisfies RequestBody<"RenameConversation">,
      }),
    deleteConversation: (chat) =>
      http.send(`/api/v1/chat/conversations/${id(chat)}`, { method: "DELETE" }),
    getConversation: (chat, { signal } = {}) =>
      http.json(`/api/v1/chat/conversations/${id(chat)}`, conversation, { signal }),

    getLeads: ({ signal } = {}) => http.json("/api/v1/leads", leads, { signal }),
    getIdeas: ({ signal } = {}) => http.json("/api/v1/ideas", ideaBriefs, { signal }),
    getLeadRecord: ({ signal } = {}) => http.json("/api/v1/leads/record", leadRecord, { signal }),
    getLeadMessages: ({ signal } = {}) =>
      http.json("/api/v1/lead-messages", leadMessages, { signal }),
    setLeadMessages: (choice) =>
      http.json("/api/v1/lead-messages", leadMessages, {
        method: "PUT",
        body: choice satisfies RequestBody<"LeadMessagesRequest">,
      }),
    testLeadRule: (rule) =>
      http.json("/api/v1/leads/rule-tests", leadRuleTest, {
        method: "POST",
        body: { rule } satisfies RequestBody<"LeadRuleRequest">,
      }),
    getLeadRuleTest: (test, { signal } = {}) =>
      http.json(`/api/v1/leads/rule-tests/${id(test)}`, leadRuleTest, { signal }),
    listGoals: ({ signal } = {}) => http.json("/api/v1/goals", goalList, { signal }),
    createGoal: (goal) =>
      http.json("/api/v1/goals", goalList, {
        method: "POST",
        body: goal satisfies RequestBody<"GoalRequest">,
      }),
    updateGoal: (goal, change) =>
      http.json(`/api/v1/goals/${id(goal)}`, goalList, {
        method: "PUT",
        body: change satisfies RequestBody<"GoalRequest">,
      }),
    pauseGoal: (goal, paused) =>
      http.json(`/api/v1/goals/${id(goal)}`, goalList, {
        method: "PATCH",
        body: { paused } satisfies RequestBody<"PauseGoalRequest">,
      }),
    deleteGoal: (goal) => http.json(`/api/v1/goals/${id(goal)}`, goalList, { method: "DELETE" }),
    runGoal: async (goal) =>
      (await http.json(`/api/v1/goals/${id(goal)}/runs`, goalRuns, { method: "POST" })).runs,
    listGoalRuns: async (goal, { signal } = {}) =>
      (await http.json(`/api/v1/goals/${id(goal)}/runs`, goalRuns, { signal })).runs,
    getGoalReport: (goal, run, { signal } = {}) =>
      http.json(`/api/v1/goals/${id(goal)}/runs/${id(run)}`, goalReport, { signal }),

    getSession: (call) => getSession(http, call),
    signIn: (password, name, organisation) => signIn(http, password, name, organisation),
    signInWithCode: (code) => http.send("/api/v1/session/code", { method: "POST", body: { code } }),
    getSignInWays: (organisation, call) => getSignInWays(http, organisation, call),
    forgotPassword: (who, organisation) =>
      http.send("/api/v1/session/forgot", {
        method: "POST",
        body: { who, organisation } satisfies RequestBody<"ForgotRequest">,
      }),
    startCompanySignIn: (organisation, again) => startCompanySignIn(http, organisation, again),
    finishCompanySignIn: (answer) => finishCompanySignIn(http, answer),
    signOut: () => signOut(http),

    getOwnAccount: ({ signal } = {}) => http.json("/api/v1/account", ownAccount, { signal }),
    changePassword: (current, next) =>
      http.send("/api/v1/account/password", { method: "POST", body: { current, new: next } }),
    listOwnSessions: async ({ signal } = {}) =>
      (await http.json("/api/v1/account/sessions", ownSessions, { signal })).sessions,
    endSession: (session) =>
      http.send(`/api/v1/account/sessions/${id(session)}`, { method: "DELETE" }),
    endOtherSessions: async () =>
      (await http.json("/api/v1/account/sessions", endedSessions, { method: "DELETE" })).ended,
    beginTwoStep: () => http.json("/api/v1/account/two-step", twoStepSetup, { method: "POST" }),
    confirmTwoStep: async (code) =>
      (
        await http.json("/api/v1/account/two-step/confirm", recoveryCodes, {
          method: "POST",
          body: { code },
        })
      ).recovery_codes,
    endTwoStep: () => http.send("/api/v1/account/two-step", { method: "DELETE" }),
    newRecoveryCodes: async () =>
      (await http.json("/api/v1/account/recovery-codes", recoveryCodes, { method: "POST" }))
        .recovery_codes,
    exportOwnData: () => download("/api/v1/account/export", "my-trading-data.zip"),
    closeAccount: (name) =>
      http.send("/api/v1/account/close", {
        method: "POST",
        body: { name } satisfies RequestBody<"CloseAccountRequest">,
      }),
    exportOrganisation: () => download("/api/v1/admin/export", "trading-organisation.zip"),
    listPermissions: async ({ signal } = {}) =>
      (await http.json("/api/v1/permissions", permissionList, { signal })).permissions,

    listUsers: async ({ signal } = {}) =>
      (await http.json("/api/v1/users", userList, { signal })).users,
    addUser: ({ name, role, password, temporary = true, email = null }) =>
      http.json("/api/v1/users", user, {
        method: "POST",
        body: { name, role, password, temporary, email } satisfies RequestBody<"NewUserRequest">,
      }),
    changeUser: (name, change) =>
      http.json(`/api/v1/users/${id(name)}`, user, { method: "PATCH", body: change }),
    removeUser: (name) => http.send(`/api/v1/users/${id(name)}`, { method: "DELETE" }),
    signOutUser: (name) => http.send(`/api/v1/users/${id(name)}/sessions`, { method: "DELETE" }),
    resetTwoStep: (name) => http.send(`/api/v1/users/${id(name)}/two-step`, { method: "DELETE" }),
    getMacroSeries: ({ signal } = {}) => http.json("/api/v1/macro/series", macroList, { signal }),
    getMacroDetail: (name, days, { signal } = {}) =>
      http.json(`/api/v1/macro/series/${id(name)}?days=${days}`, macroDetail, { signal }),

    getDailySources: async ({ signal } = {}) =>
      (await http.json("/api/v1/data/status", dailySources, { signal })).sources,
    listBackfills: async ({ signal } = {}) =>
      (await http.json("/api/v1/data/backfills", backfillList, { signal })).backfills,
    startBackfill: (days) =>
      http.json("/api/v1/data/backfills", backfill, {
        method: "POST",
        body: days satisfies RequestBody<"BackfillRequest">,
      }),
    cancelBackfill: (name) =>
      http.json(`/api/v1/data/backfills/${id(name)}/cancel`, backfill, { method: "POST" }),

    getIntegrations: async ({ signal } = {}) =>
      (await http.json("/api/v1/integrations/summary", integrationSummaries, { signal }))
        .integrations,
    getAiUsage: (days, { signal } = {}) =>
      http.json(`/api/v1/admin/ai-usage?days=${days}`, aiUsage, { signal }),
    listIntegrations: async ({ signal } = {}) =>
      (await http.json("/api/v1/integrations", integrationList, { signal })).integrations,
    changeIntegration: (name, change) =>
      http.json(`/api/v1/integrations/${id(name)}`, integration, {
        method: "PATCH",
        body: change satisfies RequestBody<"IntegrationChange">,
        timeoutMs: INTEGRATION_TIMEOUT_MS,
      }),
    testIntegration: (name, settings) =>
      http.json(`/api/v1/integrations/${id(name)}/test`, testResult, {
        method: "POST",
        body: { settings } satisfies RequestBody<"IntegrationTest">,
        timeoutMs: INTEGRATION_TIMEOUT_MS,
      }),

    listModels: ({ signal } = {}) => http.json("/api/v1/admin/models", modelsView, { signal }),
    getModel: (name, { signal } = {}) =>
      http.json(`/api/v1/admin/models/${id(name)}`, modelDetail, { signal }),
    trainModel: (request) =>
      http.json("/api/v1/admin/models/trainings", training, {
        method: "POST",
        body: request satisfies RequestBody<"TrainRequest">,
      }),
    cancelTraining: (name) =>
      http.json(`/api/v1/admin/models/trainings/${id(name)}/cancel`, training, { method: "POST" }),
    moveModel: (name, request) =>
      http.json(`/api/v1/admin/models/${id(name)}/stage`, modelDetail, {
        method: "POST",
        body: request satisfies RequestBody<"StageRequest">,
      }),
    listExperiments: ({ signal } = {}) =>
      http.json("/api/v1/admin/experiments", experimentsView, { signal }),
    getExperiment: (name, { signal } = {}) =>
      http.json(`/api/v1/admin/experiments/${id(name)}`, experimentDetail, { signal }),

    getPlatformHealth: ({ signal } = {}) =>
      http.json("/api/v1/platform/health", platformOverview, { signal }),
    listJobs: ({ status, kind, offset, limit }, { signal } = {}) => {
      const query = new URLSearchParams({ offset: `${offset}`, limit: `${limit}` });
      if (status) query.set("status", status);
      if (kind) query.set("kind", kind);
      return http.json(`/api/v1/platform/jobs?${query}`, platformJobs, { signal });
    },
    retryJob: (key) =>
      http.json(`/api/v1/platform/jobs/${id(key)}/retry`, platformJob, { method: "POST" }),
    cancelJob: (key) =>
      http.json(`/api/v1/platform/jobs/${id(key)}/cancel`, platformJob, { method: "POST" }),
    getPlatformEvents: (onlyWaiting, { signal } = {}) =>
      http.json(`/api/v1/platform/events?waiting=${onlyWaiting}`, platformEvents, { signal }),
    getBackups: ({ signal } = {}) =>
      http.json("/api/v1/platform/backups", platformBackups, { signal }),

    listInvitations: async ({ signal } = {}) =>
      (await http.json("/api/v1/invitations", invitationList, { signal })).invitations,
    invite: (role, email) =>
      http.json("/api/v1/invitations", newLink, {
        method: "POST",
        body: { role, ...(email && { email }) } satisfies RequestBody<"InviteRequest">,
      }),
    makePasswordLink: (name) =>
      http.json(`/api/v1/users/${id(name)}/link`, newLink, { method: "POST" }),
    withdrawInvitation: (link) =>
      http.send(`/api/v1/invitations/${id(link)}`, { method: "DELETE" }),
    lookAtLink: (secret) =>
      http.json("/api/v1/join/look", offer, {
        method: "POST",
        body: { secret } satisfies RequestBody<"LinkRequest">,
      }),
    acceptLink: (answer) =>
      http.json("/api/v1/join", offer, {
        method: "POST",
        body: answer satisfies RequestBody<"JoinRequest">,
      }),
    getCompanyLogin: ({ signal } = {}) =>
      http.json("/api/v1/company-sign-in", companyLogin, { signal }),
    setCompanyLogin: (settings) =>
      http.json("/api/v1/company-sign-in", companyLogin, {
        method: "POST",
        body: settings satisfies RequestBody<"CompanyLoginRequest">,
      }),
    getCompanySettings: ({ signal } = {}) =>
      http.json("/api/v1/company-settings", companySettings, { signal }),
    setCompanySettings: (settings) =>
      http.json("/api/v1/company-settings", companySettings, {
        method: "POST",
        body: settings satisfies RequestBody<"CompanySettingsRequest">,
      }),
    getUsShares: ({ signal } = {}) => http.json(US_SHARES, usShares, { signal }),
    setUsShares: async (on) => {
      const saved = await http.json(US_SHARES, usShares, {
        method: "POST",
        body: { on } satisfies RequestBody<"UsSharesRequest">,
      });
      daily.forgetUnknown();
      return saved;
    },
    removeCompanyLogin: () => http.send("/api/v1/company-sign-in", { method: "DELETE" }),
    listOrganisations: ({ signal } = {}) =>
      http.json("/api/v1/platform/organisations", customerList, { signal }),
    addOrganisation: (organisation) =>
      http.json("/api/v1/platform/organisations", customer, {
        method: "POST",
        body: organisation satisfies RequestBody<"NewCustomerRequest">,
      }),
    changeOrganisation: (slug, change) =>
      http.json(`/api/v1/platform/organisations/${id(slug)}`, customer, {
        method: "PATCH",
        body: change,
      }),
    inviteAdmin: (slug) =>
      http.json(`/api/v1/platform/organisations/${id(slug)}/invitation`, newLink, {
        method: "POST",
      }),
    listPlatformActivity: (before, { signal } = {}) =>
      http.json(
        `/api/v1/platform/activity${before === null ? "" : `?before=${before}`}`,
        platformPage,
        { signal },
      ),
    getCustomerPlan: (slug, { signal } = {}) =>
      http.json(`/api/v1/platform/organisations/${id(slug)}/plan`, billing, { signal }),
    setCustomerPlan: (slug, change) =>
      http.json(`/api/v1/platform/organisations/${id(slug)}/plan`, billing, {
        method: "PUT",
        body: change,
      }),
    listAlertTargets: async ({ signal } = {}) =>
      (await http.json(TARGETS, alertTargets, { signal })).targets,
    setAlertEmail: async (address) =>
      (await http.json(`${TARGETS}/email`, alertTargets, { method: "PUT", body: { address } }))
        .targets,
    confirmAlertEmail: async (code) =>
      (
        await http.json(`${TARGETS}/email/confirm`, alertTargets, {
          method: "POST",
          body: { code },
        })
      ).targets,
    setAlertWebhook: async (url) =>
      (await http.json(`${TARGETS}/webhook`, newSigningKey, { method: "PUT", body: { url } }))
        .signing_key,
    setAlertTelegram: async (botToken, chatId) =>
      (
        await http.json(`${TARGETS}/telegram`, alertTargets, {
          method: "PUT",
          body: { bot_token: botToken, chat_id: chatId },
        })
      ).targets,
    switchAlertTarget: async (channel, enabled) =>
      (
        await http.json(`${TARGETS}/${channel}`, alertTargets, {
          method: "PATCH",
          body: { enabled },
        })
      ).targets,
    removeAlertTarget: async (channel) =>
      (await http.json(`${TARGETS}/${channel}`, alertTargets, { method: "DELETE" })).targets,
    testAlertTarget: (channel) => http.send(`${TARGETS}/${channel}/test`, { method: "POST" }),
    listBrokers: async ({ signal } = {}) =>
      (await http.json(BROKERS, brokerList, { signal })).brokers,
    connectBroker: (broker) =>
      http.json(`${BROKERS}/${id(broker)}/connect`, brokerLogin, { method: "POST" }),
    finishBrokerLogin: async (broker, { state, code }) =>
      (
        await http.json(`${BROKERS}/${id(broker)}/callback`, brokerList, {
          method: "POST",
          body: { state, code } satisfies RequestBody<"BrokerCallbackRequest">,
        })
      ).brokers,
    disconnectBroker: async (broker) =>
      (await http.json(`${BROKERS}/${id(broker)}`, brokerList, { method: "DELETE" })).brokers,
    getBrokerPortfolio: (broker, { signal } = {}) =>
      http.json(`${BROKERS}/${id(broker)}/portfolio`, brokerPortfolio, { signal }),
    getAssistantSettings: ({ signal } = {}) =>
      http.json("/api/v1/assistant/settings", assistantSettings, { signal }),
    saveAssistantSettings: (wishes) =>
      http.json("/api/v1/assistant/settings", assistantSettings, {
        method: "PUT",
        body: wishes satisfies RequestBody<"AssistantSettings">,
      }),
    getAssistantTools: async ({ signal } = {}) =>
      (await http.json("/api/v1/assistant/tools", assistantTools, { signal })).tools,
    switchAssistantTool: async (name, on) =>
      (
        await http.json(`/api/v1/assistant/tools/${id(name)}`, assistantTools, {
          method: "PUT",
          body: { on } satisfies RequestBody<"AssistantToolSwitch">,
        })
      ).tools,
    getAssistantSkills: ({ signal } = {}) => http.json(SKILLS, assistantSkills, { signal }),
    saveAssistantSkill: (skill, draft) =>
      http.json(skill === null ? SKILLS : `${SKILLS}/${id(skill)}`, assistantSkills, {
        method: skill === null ? "POST" : "PUT",
        body: draft satisfies RequestBody<"AssistantSkill">,
      }),
    removeAssistantSkill: (skill) =>
      http.json(`${SKILLS}/${id(skill)}`, assistantSkills, { method: "DELETE" }),
    getAssistantMemory: ({ signal } = {}) => http.json(MEMORY, assistantMemory, { signal }),
    saveAssistantFact: (fact) =>
      http.json(MEMORY, assistantMemory, {
        method: "POST",
        body: { fact } satisfies RequestBody<"AssistantFact">,
      }),
    removeAssistantFact: (fact) =>
      http.json(`${MEMORY}/${id(fact)}`, assistantMemory, { method: "DELETE" }),
    listMcpKeys: ({ signal } = {}) => http.json(MCP_KEYS, mcpKeys, { signal }),
    createMcpKey: (name) =>
      http.json(MCP_KEYS, newMcpKey, {
        method: "POST",
        body: { name } satisfies RequestBody<"McpKeyRequest">,
      }),
    removeMcpKey: (key) => http.json(`${MCP_KEYS}/${id(key)}`, mcpKeys, { method: "DELETE" }),
    getBilling: ({ signal } = {}) => http.json("/api/v1/billing", billing, { signal }),
    changePlan: (plan) =>
      http.json("/api/v1/billing/plan", billing, {
        method: "POST",
        body: { plan } satisfies RequestBody<"PlanRequest">,
      }),
    getLimits: ({ signal } = {}) => http.json("/api/v1/paper/account", limitsOf, { signal }),
    setLimits: (limits, reason) =>
      http.json("/api/v1/paper/limits", limitsOf, { method: "POST", body: { limits, reason } }),
  };
}
