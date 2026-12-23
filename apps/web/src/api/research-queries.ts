import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "./context";
import { researchAnswer, researchRuns, researchState } from "./http/analyst-shapes";
import { runTool } from "./tool-queries";
import type { ResearchStatus } from "./types";

/** Research has no endpoints of its own. It is four tools, run by name. */

const SECOND = 1000;
/** The most that one call gives. */
export const MAX_RUNS = 50;

export const isActive = (status: ResearchStatus): boolean =>
  status === "queued" || status === "running";

const keys = {
  all: ["research"],
  runs: ["research", "runs"],
  report: (id: string) => ["research", "report", id],
} as const;

/** Newest first. */
export const useResearchRuns = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.runs,
    queryFn: ({ signal }) =>
      runTool(api, "list_research_runs", { limit: MAX_RUNS }, researchRuns, { signal }),
    // The chat can start runs too, so look now and then even when none is under way.
    refetchInterval: ({ state }) =>
      state.data?.data.runs.some(({ status }) => isActive(status)) ? 3 * SECOND : 15 * SECOND,
  });
};

export const useResearchReport = (id: string) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.report(id),
    queryFn: ({ signal }) =>
      runTool(api, "get_research_report", { run_id: id }, researchAnswer, { signal }),
    refetchInterval: ({ state }) =>
      state.data && isActive(state.data.data.status) ? 2 * SECOND : false,
  });
};

/** Costs model tokens. The backend limits how many may wait and how many run in a day. */
export const useStartResearch = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (args: { symbol: string; question: string }) =>
      runTool(api, "start_research", args, researchState, {}),
    onSettled: () => client.invalidateQueries({ queryKey: keys.runs }),
  });
};

export const useCancelResearch = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => runTool(api, "cancel_research", { run_id: id }, researchState, {}),
    onSettled: () => client.invalidateQueries({ queryKey: keys.all }),
  });
};
