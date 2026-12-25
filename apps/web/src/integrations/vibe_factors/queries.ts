import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "@/api/context";
import type { FactorRun, FactorSpec } from "@/api/types";

const KEY = "vibe_factors";
const SOON_MS = 1500;

export const isUnderWay = ({ state }: FactorRun): boolean =>
  state === "queued" || state === "running";

export const useFactors = () => {
  const api = useApi();
  return useQuery({
    queryKey: [KEY, "factors"],
    queryFn: ({ signal }) => api.getFactors({ signal }),
    staleTime: Infinity,
  });
};

export const useFactorRuns = () => {
  const api = useApi();
  return useQuery({
    queryKey: [KEY, "runs"],
    queryFn: ({ signal }) => api.listFactorRuns({ signal }),
    refetchInterval: ({ state }) => (state.data?.runs.some(isUnderWay) ? SOON_MS : false),
  });
};

export const useFactorRun = (id: string | null) => {
  const api = useApi();
  return useQuery({
    enabled: id !== null,
    queryKey: [KEY, "run", id],
    queryFn: ({ signal }) => api.getFactorRun(id ?? "", { signal }),
    refetchInterval: ({ state }) => (state.data && isUnderWay(state.data) ? SOON_MS : false),
  });
};

export const useStartFactorRun = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (spec: FactorSpec) => api.startFactorRun(spec),
    onSettled: () => client.invalidateQueries({ queryKey: [KEY, "runs"] }),
  });
};

export const useCancelFactorRun = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.cancelFactorRun(id),
    onSettled: () => client.invalidateQueries({ queryKey: [KEY] }),
  });
};
