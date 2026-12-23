import {
  queryOptions,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import type { HarnessApi } from "./client";
import { useApi } from "./context";
import type { AccountSnapshot, BacktestJob, BacktestSpec, OrderTicket, Timeframe } from "./types";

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
  account: ["paper", "account"],
  backtests: ["backtests"],
  backtestJobs: ["backtest-jobs"],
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

const refreshAccount = (client: QueryClient) =>
  client.invalidateQueries({ queryKey: keys.account });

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
    onError: () => refreshAccount(client),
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

export const useConversations = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.conversations,
    queryFn: ({ signal }) => api.listConversations({ signal }),
  });
};
