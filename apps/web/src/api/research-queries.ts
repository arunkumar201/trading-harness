import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError } from "./client";
import { useApi } from "./context";
import { researchAnswer, researchRuns, researchState } from "./http/analyst-shapes";
import { runTool } from "./tool-queries";
import type { ResearchClaim, ResearchDepth, ResearchStatus } from "./types";

/** A claim that rests on headlines alone. It is shown apart and never as a finding. */
export const isHeadline = ({ sources }: ResearchClaim): boolean =>
  sources.length > 0 && sources.every((id) => id.startsWith("news-"));

/** Research has no endpoints of its own. It is four tools, run by name. */

const SECOND = 1000;
/** The most that one call gives. */
export const MAX_RUNS = 50;

export const isActive = (status: ResearchStatus): boolean =>
  status === "queued" || status === "running";

const keys = {
  all: ["research"],
  options: ["research", "options"],
  runs: ["research", "runs"],
  report: (id: string) => ["research", "report", id],
} as const;

/** What may be started now. Read often enough to follow an admin's switch. */
export const useResearchOptions = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.options,
    queryFn: ({ signal }) => api.getResearchOptions({ signal }),
    refetchInterval: 15 * SECOND,
  });
};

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

export const useResearchReport = (id: string | null) => {
  const api = useApi();
  return useQuery({
    enabled: id !== null,
    queryKey: keys.report(id ?? ""),
    queryFn: ({ signal }) =>
      runTool(api, "get_research_report", { run_id: id }, researchAnswer, { signal }),
    refetchInterval: ({ state }) =>
      state.data && isActive(state.data.data.status) ? 2 * SECOND : false,
  });
};

/**
 * Why a run that a link asked for can't be had, or null. The tool answers for a run that is gone with
 * the same error as anything else it refuses, so the list of runs has to agree.
 */
export const useResearchRefusal = (id: string | null): Error | null => {
  const { data, error } = useResearchReport(id);
  const { data: list } = useResearchRuns();
  if (data || !list || list.data.runs.some(({ run_id }) => run_id === id)) return null;
  return error instanceof ApiError && error.status >= 400 && error.status < 500 ? error : null;
};

/** Costs model tokens. The backend limits how many may wait and how many run in a day. */
export const useStartResearch = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      depth,
      ...args
    }: {
      symbol: string;
      question: string;
      depth?: ResearchDepth;
      researchers?: string[];
    }) =>
      runTool(
        api,
        "start_research",
        // Backends from before the committee don't know the word.
        !depth || depth === "standard" ? args : { ...args, depth },
        researchState,
        {},
      ),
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
