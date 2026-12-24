import { useQuery } from "@tanstack/react-query";

import { useApi } from "./context";

const MINUTE = 60_000;

/** The list changes once a day, so a slow look is enough. */
export const useLeads = () => {
  const api = useApi();
  return useQuery({
    queryKey: ["leads", "today"],
    queryFn: ({ signal }) => api.getLeads({ signal }),
    refetchInterval: 5 * MINUTE,
  });
};

export const useLeadRecord = () => {
  const api = useApi();
  return useQuery({
    queryKey: ["leads", "record"],
    queryFn: ({ signal }) => api.getLeadRecord({ signal }),
    refetchInterval: 5 * MINUTE,
  });
};
