import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { useApi } from "./context";
import type { JobFilter } from "./types";

/** What an operator reads about the platform itself. Each is read again while its page is open. */

const EVERY = 10_000;
export const PLATFORM_KEY = ["platform"] as const;

export const usePlatformHealth = () => {
  const api = useApi();
  return useQuery({
    queryKey: [...PLATFORM_KEY, "health"],
    queryFn: ({ signal }) => api.getPlatformHealth({ signal }),
    refetchInterval: EVERY,
  });
};

export const useJobs = (filter: JobFilter) => {
  const api = useApi();
  return useQuery({
    queryKey: [...PLATFORM_KEY, "jobs", filter],
    queryFn: ({ signal }) => api.listJobs(filter, { signal }),
    refetchInterval: EVERY,
    placeholderData: keepPreviousData,
  });
};

export const usePlatformEvents = (onlyWaiting: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: [...PLATFORM_KEY, "events", onlyWaiting],
    queryFn: ({ signal }) => api.getPlatformEvents(onlyWaiting, { signal }),
    refetchInterval: EVERY,
    placeholderData: keepPreviousData,
  });
};

export const useBackups = () => {
  const api = useApi();
  return useQuery({
    queryKey: [...PLATFORM_KEY, "backups"],
    queryFn: ({ signal }) => api.getBackups({ signal }),
    refetchInterval: 6 * EVERY,
  });
};
