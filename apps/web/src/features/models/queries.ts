import { queryOptions, useQuery } from "@tanstack/react-query";

import type { HarnessApi } from "@/api/client";
import { useApi } from "@/api/context";
import type { ModelsView } from "@/api/types";

/** `keys.integrations` starts every one, so an admin's change refreshes them as well. */
const base = ["integrations", "models"] as const;
const SECOND = 1000;

const isBusy = (data: ModelsView | undefined): boolean =>
  data !== undefined &&
  (data.trainings.some(({ state }) => state === "queued" || state === "running") ||
    data.models.some(({ moving_to }) => moving_to !== null));

export const useModels = () => {
  const api = useApi();
  return useQuery({
    queryKey: [...base, "list"],
    queryFn: ({ signal }) => api.listModels({ signal }),
    refetchInterval: ({ state }) => (isBusy(state.data) ? 3 : 30) * SECOND,
  });
};

export const useModel = (id: string) => {
  const api = useApi();
  return useQuery({
    queryKey: [...base, "one", id],
    queryFn: ({ signal }) => api.getModel(id, { signal }),
    // The stage can change while the drawer is open. The report never does.
    refetchInterval: ({ state }) => (state.data?.model.moving_to ? 2 : 30) * SECOND,
  });
};

export const useExperiments = () => {
  const api = useApi();
  return useQuery({
    queryKey: [...base, "experiments"],
    queryFn: ({ signal }) => api.listExperiments({ signal }),
    refetchInterval: 60 * SECOND,
  });
};

export const experimentQuery = (api: HarnessApi, id: string) =>
  queryOptions({
    queryKey: [...base, "experiment", id],
    queryFn: ({ signal }) => api.getExperiment(id, { signal }),
    staleTime: 60 * SECOND,
  });
