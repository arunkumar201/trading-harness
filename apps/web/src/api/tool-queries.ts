import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";

import type { CallOptions, HarnessApi } from "./client";
import { useApi } from "./context";
import type { Decode } from "./http/decode";
import { decoded } from "./http/errors";
import { type AlertDraft, alertNotifications, serverAlerts } from "./http/tool-shapes";
import { keys as queryKeys, useServices } from "./queries";
import type { ToolResult } from "./types";

/** Alerts have no endpoints of their own. They are tools, run by name. */

const SECOND = 1000;
/** The most that one call gives. */
export const LIST_LIMIT = 200;

export type ToolAnswer<T> = Omit<ToolResult, "data"> & { data: T };

/** Runs a tool and checks the shape of its `data`. */
export async function runTool<T>(
  api: HarnessApi,
  name: string,
  args: object,
  decode: Decode<T>,
  options: CallOptions,
): Promise<ToolAnswer<T>> {
  const result = await api.runTool(name, args, options);
  return { ...result, data: decoded(() => decode(result.data, "data"), 200) };
}

const keys = {
  alerts: ["alerts", "list"],
  notifications: ["alerts", "notifications"],
} as const;

/**
 * Whether the backend keeps alerts itself. `data` is undefined until it has said so. Without live
 * prices it says `not_configured`: its price alerts could never fire.
 */
export const useHasServerAlerts = () => {
  const { data, error, refetch } = useServices();
  return {
    data: data?.services.some(
      ({ tools, health }) => tools.includes("list_alerts") && health !== "not_configured",
    ),
    error,
    refetch,
  };
};

export const useServerAlerts = () => {
  const api = useApi();
  return useQuery({
    queryKey: keys.alerts,
    queryFn: ({ signal }) =>
      runTool(api, "list_alerts", { limit: LIST_LIMIT }, serverAlerts, { signal }),
    // The chat can make alerts too, and an alert ends when it fires.
    refetchInterval: 15 * SECOND,
  });
};

export const useAlertNotifications = (enabled = true) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.notifications,
    queryFn: ({ signal }) =>
      runTool(api, "list_notifications", { limit: LIST_LIMIT }, alertNotifications, { signal }),
    enabled,
    refetchInterval: 5 * SECOND,
    // An alert matters most when the person is looking at something else.
    refetchIntervalInBackground: true,
  });
};

/**
 * How many alert messages nobody has read, for a count on a tab. Null while the backend hasn't said,
 * and where this browser keeps the alerts, which have no messages.
 */
export const useUnreadAlerts = (): number | null => {
  const onServer = useHasServerAlerts().data === true;
  const { data } = useAlertNotifications(onServer);
  return onServer ? (data?.data.unread ?? null) : null;
};

/** What several companies told NSE. The backend answers for one company at a time. */
export const useAnnouncementsOf = (tickers: readonly string[]) => {
  const api = useApi();
  const answers = useQueries({
    queries: tickers.map((ticker) => ({
      queryKey: queryKeys.announcements(ticker),
      queryFn: ({ signal }: CallOptions) => api.getAnnouncements(ticker, { signal }),
      staleTime: 5 * 60 * SECOND,
    })),
  });
  const failed = answers.filter(({ error }) => error);
  return {
    answers,
    isLoading: answers.some(({ isPending }) => isPending),
    /** Set only when no company at all could be read. */
    error: answers.length && failed.length === answers.length ? (failed[0]?.error ?? null) : null,
    /** Some of what is shown may be missing or from before. */
    isOld: failed.length > 0,
    retry: () => failed.forEach(({ refetch }) => void refetch()),
  };
};

/** A tool that changes alerts or notifications. Both lists are read again after it. */
const useAlertTool = <Args>(name: string, toArgs: (args: Args) => object) => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (args: Args) => api.runTool(name, toArgs(args)),
    onSettled: () => client.invalidateQueries({ queryKey: ["alerts"] }),
  });
};

export const useCreateAlert = () => useAlertTool("create_alert", (alert: AlertDraft) => alert);

export const useSetAlertEnabled = () =>
  useAlertTool("set_alert_enabled", (alert: { id: string; enabled: boolean }) => ({
    alert_id: alert.id,
    enabled: alert.enabled,
  }));

export const useDeleteAlert = () =>
  useAlertTool("delete_alert", (id: string) => ({ alert_id: id }));

export const useMarkRead = () =>
  useAlertTool("mark_notifications_read", (ids: string[]) => ({ notification_ids: ids }));
