import { useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "./context";

const SECOND = 1000;
const keys = { sources: ["data", "sources"], backfills: ["data", "backfills"] } as const;

/** How complete the prices of each source are that the backend collects. */
export const useDailySources = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.sources,
    queryFn: ({ signal }) => api.getDailySources({ signal }),
    refetchInterval: 30 * SECOND,
  });
};

/** Past days that are being loaded, or were. Read often only while one runs. */
export const useBackfills = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.backfills,
    queryFn: ({ signal }) => api.listBackfills({ signal }),
    refetchInterval: ({ state }) =>
      state.data?.some(({ status }) => status === "queued" || status === "running")
        ? 3 * SECOND
        : 30 * SECOND,
  });
};

export const useRefreshData = () => {
  const client = useQueryClient();
  return () => void client.invalidateQueries({ queryKey: ["data"] });
};
