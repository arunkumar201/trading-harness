import {
  keepPreviousData,
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";

import type { HarnessApi } from "./client";
import { useApi } from "./context";
import type {
  AccountSnapshot,
  AssistantWishes,
  SkillDraft,
  AuditFilter,
  BacktestJob,
  BacktestSpec,
  EventFilter,
  Layout,
  MarketNow,
  Money,
  OrderChange,
  OrderTicket,
  Timeframe,
  TradingState,
} from "./types";

const SECOND = 1000;
const MINUTE = 60 * SECOND;

/** One place for cache keys, so a write refreshes exactly what it changed. */
export const keys = {
  session: ["session"],
  services: ["services"],
  status: ["status"],
  guide: ["guide"],
  instruments: ["market", "instruments"],
  listingSearch: (query: string) => ["market", "search", query],
  listings: (symbols: readonly string[]) => ["market", "listings", ...symbols],
  markets: ["market", "markets"],
  overview: ["market", "overview"],
  regime: ["market", "regime"],
  screener: ["market", "screener"],
  bars: (symbol: string, timeframe: Timeframe) => ["market", "bars", symbol, timeframe],
  events: ["events"],
  announcements: (ticker: string) => ["announcements", ticker],
  announcementFeed: (tickers: readonly string[] | null) => ["announcement-feed", tickers],
  timeline: (symbol: string) => ["timeline", symbol],
  impacts: (ticker: string | null) => ["impacts", ticker],
  forecastRankings: (horizon: number, allowExperimental: boolean) => [
    "forecasts",
    "rankings",
    horizon,
    allowExperimental,
  ],
  forecasts: (symbol: string, horizon: number) => ["forecasts", "stock", symbol, horizon],
  forecastHistory: (symbol: string, horizon: number) => ["forecasts", "history", symbol, horizon],
  account: ["paper", "account"],
  orders: ["paper", "orders"],
  risk: ["paper", "risk"],
  performance: ["paper", "performance"],
  limits: ["paper", "limits"],
  users: ["users"],
  permissions: ["permissions"],
  invitations: ["invitations"],
  organisations: ["organisations"],
  platformActivity: ["organisations", "activity"],
  companyLogin: ["company-login"],
  companySettings: ["company-settings"],
  usShares: ["company-settings", "us-shares"],
  signInWays: ["sign-in-ways"],
  billing: ["billing"],
  customerPlan: (slug: string) => ["organisations", slug, "plan"] as const,
  alertTargets: ["alert-targets"],
  brokers: ["brokers"],
  // Not under "brokers", which is asked again every minute.
  brokerPortfolio: (broker: string) => ["broker-portfolio", broker] as const,
  mcpKeys: ["mcp-keys"],
  assistantSettings: ["assistant-settings"],
  // Not under "paper": a confirm would refetch the list and take the answered card away at once.
  paperDrafts: ["paper-drafts"],
  assistantTools: ["assistant-tools"],
  assistantSkills: ["assistant-skills"],
  assistantMemory: ["assistant-memory"],
  me: ["me"],
  mySessions: ["me", "sessions"],
  audit: ["audit"],
  backtests: ["backtests"],
  backtestJobs: ["backtest-jobs"],
  // Not under "backtests", which a new run refreshes.
  backtestRules: ["backtest-rules"],
  backtest: (id: string) => ["backtests", id],
  runBacktest: ["run-backtest"],
  layouts: ["layouts"],
  integrations: ["integrations"],
  integrationList: ["integrations", "all"],
  watchlist: ["watchlist"],
  workspace: ["workspace"],
  conversations: ["conversations"],
  conversation: (id: string) => ["conversations", id],
} as const;

export const instrumentsQuery = (api: HarnessApi) =>
  queryOptions({
    queryKey: keys.instruments,
    queryFn: ({ signal }) => api.listInstruments({ signal }),
    staleTime: 60 * MINUTE,
  });

/**
 * The markets of the company while it has more than Indian ones, each as it is now. With India alone
 * it is empty and asked for once, since nothing on the screen says which market it is.
 */
export const useMarkets = (): readonly MarketNow[] => {
  const api = useApi();
  const { data } = useQuery({
    queryKey: keys.markets,
    queryFn: ({ signal }) => api.getMarkets({ signal }),
    staleTime: 30 * SECOND,
    refetchInterval: ({ state }) => (state.data && isAbroad(state.data) ? 30 * SECOND : false),
    // Without an answer the app is as it is with India alone.
    retry: false,
  });
  return data && isAbroad(data) ? data : NO_MARKETS;
};
const NO_MARKETS: readonly MarketNow[] = [];
const isAbroad = (markets: readonly MarketNow[]) => markets.some(({ country }) => country !== "IN");

/** The signal stops a request whose words were typed over. */
export const listingSearchQuery = (api: HarnessApi, query: string) =>
  queryOptions({
    queryKey: keys.listingSearch(query),
    queryFn: ({ signal }) => api.searchListings(query, { signal }),
    enabled: query !== "",
    staleTime: MINUTE,
  });

/** Exactly these symbols, such as a stock of the address that has no price. 100 at most. */
export const listingsQuery = (api: HarnessApi, symbols: readonly string[]) =>
  queryOptions({
    queryKey: keys.listings(symbols),
    queryFn: ({ signal }) => api.getListings(symbols, { signal }),
    enabled: symbols.length > 0,
    staleTime: 10 * MINUTE,
  });

export const barsQuery = (api: HarnessApi, symbol: string, timeframe: Timeframe) =>
  queryOptions({
    queryKey: keys.bars(symbol, timeframe),
    queryFn: ({ signal }) => api.getBars(symbol, timeframe, { signal }),
    staleTime: MINUTE,
  });

/** Kept until the backend refuses a call for lack of a sign-in. The app itself also watches it. */
export const useSession = ({ watch = false }: { watch?: boolean } = {}) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.session,
    queryFn: ({ signal }) => api.getSession({ signal }),
    staleTime: Infinity,
    retry: false,
    // An admin can change the role of someone at work, or end their session.
    refetchInterval: ({ state: { data } }) =>
      watch && data?.required && data.authenticated ? 10 * SECOND : false,
  });
};

/** Who may sign in. Only an admin may ask. */
export const useUsers = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.users,
    queryFn: ({ signal }) => api.listUsers({ signal }),
    refetchInterval: 30 * SECOND,
  });
};

/** What each role may do. It only changes with a new version of the backend. */
export const usePermissions = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.permissions,
    queryFn: ({ signal }) => api.listPermissions({ signal }),
    staleTime: Infinity,
  });
};

/** The links of the caller's organisation that still work. Only an admin may ask. */
export const useInvitations = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.invitations,
    queryFn: ({ signal }) => api.listInvitations({ signal }),
    refetchInterval: 30 * SECOND,
  });
};

/** The company's own sign-in. Only an admin may ask. */
export const useCompanyLogin = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.companyLogin,
    queryFn: ({ signal }) => api.getCompanyLogin({ signal }),
    // A form is filled in from this, and must not change under somebody's hands.
    refetchOnWindowFocus: false,
  });
};

/** Where the company is and what it trades. */
export const companySettings = (api: HarnessApi) =>
  queryOptions({
    queryKey: keys.companySettings,
    queryFn: ({ signal }) => api.getCompanySettings({ signal }),
    refetchOnWindowFocus: false, // as above
  });
export const useCompanySettings = () => useQuery(companySettings(useApi()));

/** Whether the company has US shares beside the Indian ones. */
export const useUsShares = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.usShares,
    queryFn: ({ signal }) => api.getUsShares({ signal }),
    refetchOnWindowFocus: false,
  });
};

/** Before anyone is signed in. Without an answer the page offers a name and a password alone. */
export const useSignInWays = (organisation: string | null) => {
  const api = useApi();
  return useQuery({
    queryKey: [...keys.signInWays, organisation],
    queryFn: ({ signal }) => api.getSignInWays(organisation, { signal }),
    staleTime: 60 * SECOND,
  });
};

/** The customers on this server. Only an operator may ask. */
export const useOrganisations = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.organisations,
    queryFn: ({ signal }) => api.listOrganisations({ signal }),
  });
};

/** What was done to the organisations as such, for an operator. */
export const usePlatformActivity = () => {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: keys.platformActivity,
    queryFn: ({ pageParam, signal }) => api.listPlatformActivity(pageParam, { signal }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next,
  });
};

/** One customer's plan, for an operator. */
export const useCustomerPlan = (slug: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.customerPlan(slug),
    queryFn: ({ signal }) => api.getCustomerPlan(slug, { signal }),
  });
};

/** Where the organisation's alerts go. Only an admin may ask. */
export const useAlertTargets = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.alertTargets,
    queryFn: ({ signal }) => api.listAlertTargets({ signal }),
  });
};

/** The brokers a person can connect. Asked again, because each login ends in the early morning. */
export const useBrokers = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.brokers,
    queryFn: ({ signal }) => api.listBrokers({ signal }),
    refetchInterval: MINUTE,
  });
};

/** What the person holds at one connected broker. */
export const useBrokerPortfolio = (broker: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.brokerPortfolio(broker),
    queryFn: ({ signal }) => api.getBrokerPortfolio(broker, { signal }),
  });
};

export const usePaperDrafts = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.paperDrafts,
    queryFn: ({ signal }) => api.getDrafts({ signal }),
    // The chat drafts while this page is open, and a draft lasts only five minutes.
    refetchInterval: 10_000,
  });
};

export const useAssistantSettings = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.assistantSettings,
    queryFn: ({ signal }) => api.getAssistantSettings({ signal }),
  });
};

export const useSaveAssistantSettings = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (wishes: AssistantWishes) => api.saveAssistantSettings(wishes),
    onSuccess: (saved) => client.setQueryData(keys.assistantSettings, saved),
  });
};

export const useAssistantTools = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.assistantTools,
    queryFn: ({ signal }) => api.getAssistantTools({ signal }),
  });
};

export const useSwitchAssistantTool = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, on }: { name: string; on: boolean }) => api.switchAssistantTool(name, on),
    onSuccess: (tools) => client.setQueryData(keys.assistantTools, tools),
  });
};

export const useAssistantSkills = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.assistantSkills,
    queryFn: ({ signal }) => api.getAssistantSkills({ signal }),
  });
};

export const useSaveAssistantSkill = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, draft }: { id: string | null; draft: SkillDraft }) =>
      api.saveAssistantSkill(id, draft),
    onSuccess: (saved) => client.setQueryData(keys.assistantSkills, saved),
  });
};

export const useRemoveAssistantSkill = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.removeAssistantSkill(id),
    onSuccess: (saved) => client.setQueryData(keys.assistantSkills, saved),
  });
};

export const useAssistantMemory = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.assistantMemory,
    queryFn: ({ signal }) => api.getAssistantMemory({ signal }),
  });
};

export const useSaveAssistantFact = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (fact: string) => api.saveAssistantFact(fact),
    onSuccess: (saved) => client.setQueryData(keys.assistantMemory, saved),
  });
};

export const useRemoveAssistantFact = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.removeAssistantFact(id),
    onSuccess: (saved) => client.setQueryData(keys.assistantMemory, saved),
  });
};

/** The keys for the person's own assistants. A viewer may not ask. */
export const useMcpKeys = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.mcpKeys,
    queryFn: ({ signal }) => api.listMcpKeys({ signal }),
  });
};

/** The customer's plan and what is used of it. */
export const useBilling = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.billing,
    queryFn: ({ signal }) => api.getBilling({ signal }),
    refetchInterval: 30 * SECOND,
  });
};

/** Your own login. */
export const useOwnAccount = () => {
  const api = useApi();
  return useQuery({ queryKey: keys.me, queryFn: ({ signal }) => api.getOwnAccount({ signal }) });
};

export const useOwnSessions = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.mySessions,
    queryFn: ({ signal }) => api.listOwnSessions({ signal }),
    refetchInterval: 10 * SECOND,
  });
};

/** Every limit, to edit. Not refreshed by itself, so that nothing moves under the person's hands. */
export const useLimits = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.limits,
    queryFn: ({ signal }) => api.getLimits({ signal }),
    staleTime: Infinity,
    gcTime: 0,
  });
};

export const useServices = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.services,
    queryFn: ({ signal }) => api.getServices({ signal }),
    refetchInterval: MINUTE,
  });
};

/** Which integrations are on. Often enough that a screen follows an operator's switch in seconds. */
export const useIntegrations = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.integrations,
    queryFn: ({ signal }) => api.getIntegrations({ signal }),
    refetchInterval: 15 * SECOND,
  });
};

/** All about each. Only an operator may ask. */
export const useIntegrationList = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.integrationList,
    queryFn: ({ signal }) => api.listIntegrations({ signal }),
    refetchInterval: 15 * SECOND,
  });
};

export const useStatus = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.status,
    queryFn: ({ signal }) => api.getStatus({ signal }),
    refetchInterval: 30 * SECOND,
  });
};

/** Steps are done elsewhere in the app, so it is asked again each time it comes into view. */
export const useGuide = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.guide,
    queryFn: ({ signal }) => api.getGuide({ signal }),
    refetchInterval: ({ state: { data } }) => (data?.hidden ? false : 30 * SECOND),
    retry: false,
  });
};

export const useHideGuide = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (hidden: boolean) => api.hideGuide(hidden),
    onSuccess: async (guide) => {
      await client.cancelQueries({ queryKey: keys.guide });
      client.setQueryData(keys.guide, guide);
    },
  });
};

export const useInstruments = () => useQuery(instrumentsQuery(useApi()));
export const useListings = (symbols: readonly string[]) =>
  useQuery(listingsQuery(useApi(), symbols.slice(0, 100)));

export const useOverview = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.overview,
    queryFn: ({ signal }) => api.getOverview({ signal }),
    staleTime: MINUTE,
    // It stands beside prices that move, so it can't stay as it was when the page opened.
    refetchInterval: MINUTE,
  });
};

export const useRegime = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.regime,
    queryFn: ({ signal }) => api.getRegime({ signal }),
    // It changes once a day, but a page can stay open for longer than that.
    refetchInterval: 5 * MINUTE,
  });
};

export const useScreener = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.screener,
    queryFn: ({ signal }) => api.getScreener({ signal }),
    staleTime: MINUTE,
  });
};

export const useBars = (symbol: string, timeframe: Timeframe) =>
  useQuery(barsQuery(useApi(), symbol, timeframe));

/** Bars that were loaded before a break in the prices can miss some, or hold one that has changed. */
export const useRefreshBars = () => {
  const client = useQueryClient();
  return useCallback(
    () => void client.invalidateQueries({ queryKey: ["market", "bars"] }),
    [client],
  );
};

/**
 * A one-minute bar of `symbol` changed after it had closed. A chart on screen puts it in place
 * itself, so one-minute bars are only asked for again when they are on the way or next shown. Larger
 * bars are asked for again.
 */
export const useBarCorrected = () => {
  const client = useQueryClient();
  return useCallback(
    (symbol: string) => {
      const oneMinute = keys.bars(symbol, "1m");
      void client.invalidateQueries({
        queryKey: oneMinute,
        refetchType: client.isFetching({ queryKey: oneMinute }) ? "active" : "none",
      });
      for (const timeframe of ["5m", "15m", "1h"] as const) {
        void client.invalidateQueries({ queryKey: keys.bars(symbol, timeframe) });
      }
    },
    [client],
  );
};

export const useEvents = (limit = 50, filter: EventFilter = {}) => {
  const api = useApi();
  return useQuery({
    queryKey: [...keys.events, limit, filter],
    queryFn: ({ signal }) => api.getEvents(limit, { ...filter, signal }),
    enabled: filter.symbols?.length !== 0,
    refetchInterval: 2 * MINUTE,
  });
};

export const useAnnouncements = (ticker: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.announcements(ticker),
    queryFn: ({ signal }) => api.getAnnouncements(ticker, { signal }),
    staleTime: 5 * MINUTE,
    refetchInterval: 2 * MINUTE,
  });
};

/** Several companies in one list. Every company when `tickers` is null. */
export const useAnnouncementFeed = (tickers: readonly string[] | null, enabled: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.announcementFeed(tickers),
    queryFn: ({ signal }) => api.getAnnouncementFeed(tickers, { signal }),
    enabled,
    staleTime: 5 * MINUTE,
    refetchInterval: 2 * MINUTE,
  });
};

/** What happened to one stock. Read again while it is open, so that new items appear. */
export const useTimeline = (symbol: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.timeline(symbol),
    queryFn: ({ signal }) => api.getTimeline(symbol, { signal }),
    refetchInterval: MINUTE,
  });
};

/** Every stock when `ticker` is null. */
export const useImpacts = (ticker: string | null) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.impacts(ticker),
    queryFn: ({ signal }) => api.getImpacts(ticker, { signal }),
    refetchInterval: 2 * MINUTE,
  });
};

/** The account as of its last change. Live profit and loss comes from quotes, not from polling this. */
export const useAccount = <T = AccountSnapshot>(select?: (account: AccountSnapshot) => T) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.account,
    queryFn: ({ signal }) => api.getAccount({ signal }),
    // Waiting orders fill on the server without this page asking, so look again now and then.
    refetchInterval: 5 * SECOND,
    ...(select ? { select } : {}),
  });
};

const selectSynthetic = (account: AccountSnapshot) => account.synthetic;

/**
 * Whether the account strip already says that everything is a sample. A panel with sample data then
 * needs no badge of its own.
 */
export const useAccountIsSample = (): boolean => useAccount(selectSynthetic).data === true;

/**
 * Orders from before the ones that the account carries. The account is what follows a waiting order
 * closely, so this looks again only now and then.
 */
export const useOrderHistory = () => {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: keys.orders,
    queryFn: ({ pageParam, signal }) => api.getOrders(pageParam, { signal }),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: MINUTE,
  });
};

/**
 * Grows by one point for each session, so there is no need to ask often. Only when the account is
 * already in another session than this answer, `session`, is it asked again right away.
 */
export const usePerformance = (session?: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.performance,
    queryFn: ({ signal }) => api.getPerformance({ signal }),
    refetchInterval: ({ state: { data } }) =>
      data && session && data.as_of !== session ? 2 * SECOND : MINUTE,
  });
};

export const useForecastRankings = (horizon: number, allowExperimental: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecastRankings(horizon, allowExperimental),
    queryFn: ({ signal }) => api.getForecastRankings(horizon, allowExperimental, { signal }),
    staleTime: MINUTE,
    // The first ones come while the page is open, once a model is trained.
    refetchInterval: ({ state }) => (state.data?.model ? false : MINUTE / 2),
  });
};

export const useForecasts = (symbol: string, horizon: number) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecasts(symbol, horizon),
    queryFn: ({ signal }) => api.getForecasts(symbol, horizon, { signal }),
    staleTime: MINUTE,
    refetchInterval: ({ state }) => (state.data?.models.length ? false : MINUTE / 2),
  });
};

export const useForecastHistory = (symbol: string, horizon: number) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecastHistory(symbol, horizon),
    queryFn: ({ signal }) => api.getForecastHistory(symbol, horizon, { signal }),
    staleTime: MINUTE,
  });
};

export const useRisk = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.risk,
    queryFn: ({ signal }) => api.getRisk({ signal }),
    refetchInterval: 5 * SECOND,
  });
};

export const useAudit = (filter: AuditFilter = {}) => {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: [...keys.audit, filter],
    queryFn: ({ pageParam, signal }) => api.getAudit(pageParam, { ...filter, signal }),
    // Another search keeps the list on the screen until its own answer is here.
    placeholderData: keepPreviousData,
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next,
    refetchInterval: 15 * SECOND,
  });
};

/**
 * Reads again everything that an order or a stop changes: the account, the use of its limits and
 * the log. A success waits for that, so a button stays off until the new state shows. A failure
 * must not: with the backend down it would keep the person waiting for the message.
 */
const refreshAccount = (client: QueryClient, error: Error | null) => {
  const fresh = Promise.all(
    [keys.account, keys.risk, keys.audit].map((queryKey) => client.invalidateQueries({ queryKey })),
  );
  void client.invalidateQueries({ queryKey: keys.orders });
  return error ? undefined : fresh;
};

export const usePlaceOrder = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (ticket: OrderTicket) => api.placeOrder(ticket),
    onSettled: (_, error) => refreshAccount(client, error),
  });
};

export const useModifyOrder = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, change }: { id: string; change: OrderChange }) =>
      api.modifyOrder(id, change),
    onSettled: (_, error) => refreshAccount(client, error),
  });
};

export const useCancelOrder = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.cancelOrder(id),
    onSettled: (_, error) => refreshAccount(client, error),
  });
};

/** A change of the trading state answers with the whole account, so it shows at once. */
function useStateChange<T>(change: (request: T) => Promise<AccountSnapshot>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: change,
    onSuccess: async (account) => {
      // An answer that was asked for before the change would put the old state back on screen.
      await client.cancelQueries({ queryKey: keys.account });
      client.setQueryData(keys.account, account);
      // A stop also cancels waiting orders.
      for (const queryKey of [keys.risk, keys.audit, keys.orders]) {
        void client.invalidateQueries({ queryKey });
      }
    },
    onError: (error) => refreshAccount(client, error),
  });
}

export const useKillSwitch = () => {
  const api = useApi();
  return useStateChange(({ engaged, reason }: { engaged: boolean; reason: string }) =>
    api.setKillSwitch(engaged, reason),
  );
};

export const useResetAccount = () => {
  const api = useApi();
  const client = useQueryClient();
  const change = useStateChange(
    ({ cash, dollars, reason }: { cash: Money; dollars?: Money | undefined; reason: string }) =>
      dollars === undefined
        ? api.resetAccount(cash, reason)
        : api.resetAccount(cash, reason, dollars),
  );
  const mutateAsync: typeof change.mutateAsync = async (...request) => {
    const account = await change.mutateAsync(...request);
    void client.invalidateQueries({ queryKey: keys.performance });
    return account;
  };
  return { ...change, mutateAsync };
};

export const useTradingState = () => {
  const api = useApi();
  return useStateChange(({ state, reason }: { state: TradingState; reason: string }) =>
    api.setTradingState(state, reason),
  );
};

export const useBacktests = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.backtests,
    queryFn: ({ signal }) => api.listBacktests({ signal }),
  });
};

/** Asked once: the rules change only when the backend does. */
export const useBacktestRules = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.backtestRules,
    queryFn: ({ signal }) => api.getBacktestRules({ signal }),
    staleTime: Infinity,
  });
};

const backtestQuery = (api: HarnessApi, id: string) =>
  queryOptions({
    queryKey: keys.backtest(id),
    queryFn: ({ signal }) => api.getBacktest(id, { signal }),
    staleTime: Infinity,
  });

export const useBacktest = (id: string | null) =>
  useQuery({ ...backtestQuery(useApi(), id ?? ""), enabled: id !== null });

/** Whole reports, in the order of `ids`. */
export const useBacktestReports = (ids: readonly string[]) => {
  const api = useApi();
  return useQueries({ queries: ids.map((id) => backtestQuery(api, id)) });
};

/** Both lists: a run that ends moves from one to the other. */
export const refreshBacktests = (client: QueryClient) =>
  Promise.all([
    client.invalidateQueries({ queryKey: keys.backtestJobs }),
    client.invalidateQueries({ queryKey: keys.backtests, exact: true }),
  ]);

export const isActive = ({ state }: BacktestJob) => state === "queued" || state === "running";

/** Runs without a report. Asked every second while one of them waits or runs. */
export const useBacktestJobs = () => {
  const api = useApi();
  const client = useQueryClient();
  return useQuery({
    queryKey: keys.backtestJobs,
    queryFn: async ({ signal }) => {
      const before = client.getQueryData<BacktestJob[]>(keys.backtestJobs) ?? [];
      const jobs = await api.listBacktestJobs({ signal });
      if (before.some(({ id }) => !jobs.some((job) => job.id === id))) {
        // One is done, so it is in the other list now.
        void client.invalidateQueries({ queryKey: keys.backtests, exact: true });
      }
      return jobs;
    },
    refetchInterval: ({ state }) => (state.data?.some(isActive) ? SECOND : false),
  });
};

export const useCancelBacktest = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.cancelBacktest(id),
    onSettled: () => refreshBacktests(client),
  });
};

export const useRunBacktest = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.runBacktest,
    mutationFn: (spec: BacktestSpec) => api.startBacktest(spec),
    onSuccess: ({ id, run }) => {
      if (run) client.setQueryData(keys.backtest(id), run);
      return refreshBacktests(client);
    },
  });
};

export const useLayouts = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.layouts,
    queryFn: ({ signal }) => api.listLayouts({ signal }),
  });
};

const refreshLayouts = (client: QueryClient) =>
  client.invalidateQueries({ queryKey: keys.layouts });

export const useSaveLayout = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (layout: Layout) => api.saveLayout(layout),
    onSettled: () => refreshLayouts(client),
  });
};

export const useDeleteLayout = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => api.deleteLayout(name),
    onSettled: () => refreshLayouts(client),
  });
};

export const useConversations = (search = "") => {
  const api = useApi();
  return useQuery({
    queryKey: search ? [...keys.conversations, "search", search] : keys.conversations,
    queryFn: ({ signal }) => api.listConversations({ signal, search }),
    // The old hits stay on the screen while the next letters are looked for.
    placeholderData: keepPreviousData,
  });
};

export const useRenameConversation = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) => api.renameConversation(id, title),
    onSettled: () => client.invalidateQueries({ queryKey: keys.conversations }),
  });
};

export const useDeleteConversation = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteConversation(id),
    onSettled: () => client.invalidateQueries({ queryKey: keys.conversations }),
  });
};
