import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { HarnessApi } from "./client";
import { useApi } from "./context";
import type { GoalList, GoalRun, NewGoal } from "./types";

const SECOND = 1000;

export const isAtWork = ({ status }: GoalRun): boolean =>
  status === "waiting" || status === "running";

/** All under one key, because every change can touch the list, the runs and the open report. */
const ALL = ["goals"];

export const useGoals = () => {
  const api = useApi();
  return useQuery({
    queryKey: [...ALL, "list"],
    queryFn: ({ signal }) => api.listGoals({ signal }),
    // The worker runs them by the clock, so look now and then too.
    refetchInterval: ({ state }) =>
      state.data?.goals.some(({ newest_run: run }) => run && isAtWork(run))
        ? 3 * SECOND
        : 60 * SECOND,
  });
};

/** Newest first. */
export const useGoalRuns = (goal: string) => {
  const api = useApi();
  return useQuery({
    queryKey: [...ALL, goal, "runs"],
    queryFn: ({ signal }) => api.listGoalRuns(goal, { signal }),
    refetchInterval: ({ state }) => (state.data?.some(isAtWork) ? 3 * SECOND : 60 * SECOND),
  });
};

/** Null while the run is at work: there is no report yet. A finished one never changes. */
export const useGoalReport = (goal: string, run: GoalRun | null) => {
  const api = useApi();
  const id = run && !isAtWork(run) ? run.id : null;
  return useQuery({
    enabled: id !== null,
    queryKey: [...ALL, goal, "report", id],
    queryFn: ({ signal }) => api.getGoalReport(goal, id ?? "", { signal }),
    staleTime: Infinity,
  });
};

function useGoalChange<Input, Output>(change: (api: HarnessApi, input: Input) => Promise<Output>) {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (input: Input) => change(api, input),
    onSettled: () => client.invalidateQueries({ queryKey: ALL }),
  });
}

export const useCreateGoal = () =>
  useGoalChange<NewGoal, GoalList>((api, goal) => api.createGoal(goal));
export const useUpdateGoal = () =>
  useGoalChange<{ id: string; goal: NewGoal }, GoalList>((api, { id, goal }) =>
    api.updateGoal(id, goal),
  );
export const usePauseGoal = () =>
  useGoalChange<{ id: string; paused: boolean }, GoalList>((api, { id, paused }) =>
    api.pauseGoal(id, paused),
  );
/** Asks for the list alone: the goal may still be open, and its reports would answer 404. */
export const useDeleteGoal = () => {
  const api = useApi();
  const client = useQueryClient();
  const list = [...ALL, "list"];
  return useMutation({
    mutationFn: (id: string) => api.deleteGoal(id),
    onSuccess: (left) => client.setQueryData(list, left),
    onSettled: () => client.invalidateQueries({ queryKey: list }),
  });
};
export const useRunGoal = () => useGoalChange<string, GoalRun[]>((api, id) => api.runGoal(id));
