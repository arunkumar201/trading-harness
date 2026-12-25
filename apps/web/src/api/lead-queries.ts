import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useApi } from "./context";
import type { LeadMessagesChoice, LeadRule, LeadRuleTest } from "./types";

const SECOND = 1000;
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

export const useIdeas = () => {
  const api = useApi();
  return useQuery({
    queryKey: ["leads", "ideas"],
    queryFn: ({ signal }) => api.getIdeas({ signal }),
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

const isActive = (test?: LeadRuleTest) => test?.state === "queued" || test?.state === "running";

/**
 * Starts the test of a rule and follows it to its end. `day` is the session of the list, because
 * new prices make a new test. A `refetch` starts a failed test again.
 */
export const useRuleTest = (rule: LeadRule, day: string) => {
  const api = useApi();
  const client = useQueryClient();
  const queryKey = ["leads", "rule-test", rule, day];
  return useQuery({
    queryKey,
    queryFn: ({ signal }) => {
      const known = client.getQueryData<LeadRuleTest>(queryKey);
      return known && isActive(known)
        ? api.getLeadRuleTest(known.id, { signal })
        : api.testLeadRule(rule);
    },
    refetchInterval: ({ state }) => (isActive(state.data) ? 2 * SECOND : false),
    staleTime: Infinity,
    // Only a press starts a test.
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
};

const MESSAGES = ["leads", "messages"];

export const useLeadMessages = () => {
  const api = useApi();
  return useQuery({ queryKey: MESSAGES, queryFn: ({ signal }) => api.getLeadMessages({ signal }) });
};

export const useSetLeadMessages = () => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (choice: LeadMessagesChoice) => api.setLeadMessages(choice),
    onSuccess: (now) => client.setQueryData(MESSAGES, now),
  });
};
