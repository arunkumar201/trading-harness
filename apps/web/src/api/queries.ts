import {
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
import type { AccountSnapshot, BacktestSpec, OrderTicket, Timeframe } from "./types";

const SECOND = 1000;
const MINUTE = 60 * SECOND;

/** One place for cache keys, so a write refreshes exactly what it changed. */
export const keys = {
  session: ["session"],
  services: ["services"],
  instruments: ["market", "instruments"],
  overview: ["market", "overview"],
  screener: ["market", "screener"],
  bars: (symbol: string, timeframe: Timeframe) => ["market", "bars", symbol, timeframe],
  events: ["events"],
  forecastRankings: (horizon: number, allowExperimental: boolean) => [
    "forecasts",
    "rankings",
    horizon,
    allowExperimental,
  ],
  forecasts: (symbol: string, horizon: number) => ["forecasts", "stock", symbol, horizon],
  forecastHistory: (symbol: string, horizon: number) => ["forecasts", "history", symbol, horizon],
  account: ["paper", "account"],
  risk: ["paper", "risk"],
  audit: ["audit"],
  backtests: ["backtests"],
  // Not under "backtests", which a new run refreshes.
  backtestRules: ["backtest-rules"],
  backtest: (id: string) => ["backtests", id],
  runBacktest: ["run-backtest"],
  conversations: ["conversations"],
  conversation: (id: string) => ["conversations", id],
} as const;

export const instrumentsQuery = (api: HarnessApi) =>
  queryOptions({
    queryKey: keys.instruments,
    queryFn: ({ signal }) => api.listInstruments({ signal }),
    staleTime: 60 * MINUTE,
  });

export const barsQuery = (api: HarnessApi, symbol: string, timeframe: Timeframe) =>
  queryOptions({
    queryKey: keys.bars(symbol, timeframe),
    queryFn: ({ signal }) => api.getBars(symbol, timeframe, { signal }),
    staleTime: MINUTE,
  });

/** Asked once. The app asks again when the backend refuses a call for lack of a sign-in. */
export const useSession = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.session,
    queryFn: ({ signal }) => api.getSession({ signal }),
    staleTime: Infinity,
    retry: false,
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

export const useInstruments = () => useQuery(instrumentsQuery(useApi()));

export const useOverview = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.overview,
    queryFn: ({ signal }) => api.getOverview({ signal }),
    staleTime: MINUTE,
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

export const useEvents = (limit = 50) => {
  const api = useApi();
  return useQuery({
    queryKey: [...keys.events, limit],
    queryFn: ({ signal }) => api.getEvents(limit, { signal }),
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

export const useForecastRankings = (horizon: number, allowExperimental: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecastRankings(horizon, allowExperimental),
    queryFn: ({ signal }) => api.getForecastRankings(horizon, allowExperimental, { signal }),
    staleTime: MINUTE,
  });
};

export const useForecasts = (symbol: string, horizon: number) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecasts(symbol, horizon),
    queryFn: ({ signal }) => api.getForecasts(symbol, horizon, { signal }),
    staleTime: MINUTE,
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

export const useAudit = () => {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: keys.audit,
    queryFn: ({ pageParam, signal }) => api.getAudit(pageParam, { signal }),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next,
    refetchInterval: 15 * SECOND,
  });
};

/** Everything that an order or a stop changes: the account, the use of its limits and the log. */
const refreshAccount = (client: QueryClient) =>
  Promise.all(
    [keys.account, keys.risk, keys.audit].map((queryKey) => client.invalidateQueries({ queryKey })),
  );

export const usePlaceOrder = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (ticket: OrderTicket) => api.placeOrder(ticket),
    onSettled: () => refreshAccount(client),
  });
};

export const useCancelOrder = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.cancelOrder(id),
    onSettled: () => refreshAccount(client),
  });
};

export const useKillSwitch = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ engaged, reason }: { engaged: boolean; reason: string }) =>
      api.setKillSwitch(engaged, reason),
    onSuccess: (account) => client.setQueryData(keys.account, account),
    onSettled: () => refreshAccount(client),
  });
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

export const useRunBacktest = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationKey: keys.runBacktest,
    mutationFn: (spec: BacktestSpec) => api.runBacktest(spec),
    onSuccess: (run) => {
      client.setQueryData(keys.backtest(run.id), run);
      return client.invalidateQueries({ queryKey: keys.backtests, exact: true });
    },
  });
};

export const useConversations = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.conversations,
    queryFn: ({ signal }) => api.listConversations({ signal }),
  });
};
