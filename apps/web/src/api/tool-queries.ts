import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, type CallOptions, type HarnessApi } from "./client";
import { useApi } from "./context";
import type { Decode } from "./http/decode";
import { decoded } from "./http/errors";
import {
  alertNotifications,
  forecastScorecard,
  predictionModels,
  serverAlerts,
  stockForecasts,
  stockRankings,
} from "./http/tool-shapes";
import { useServices } from "./queries";
import type { NewAlert, ToolResult } from "./types";

/** Predictions and alerts have no endpoints of their own. They are tools, run by name. */

const SECOND = 1000;
const MINUTE = 60 * SECOND;
/** The most that one call gives. */
export const LIST_LIMIT = 200;

export type ToolAnswer<T> = Omit<ToolResult, "data"> & { data: T };

async function runTool<T>(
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
  rankings: (horizon: number, experimental: boolean) => [
    "predictions",
    "rankings",
    horizon,
    experimental,
  ],
  forecast: (instrumentId: string, horizon: number) => [
    "predictions",
    "forecast",
    instrumentId,
    horizon,
  ],
  models: (horizon: number) => ["predictions", "models", horizon],
  scores: (horizon: number, isSample: boolean) => ["predictions", "scores", horizon, isSample],
  alerts: ["alerts", "list"],
  notifications: ["alerts", "notifications"],
} as const;

/** A forecast that isn't there. The backend makes them in the background, so it may come. */
export const isNotSaved = (error: unknown): boolean =>
  error instanceof ApiError && error.code === "tool_error";

const untilSaved = ({ state }: { state: { error: Error | null } }) =>
  isNotSaved(state.error) && 15 * SECOND;

export const useStockRankings = (horizon: number, allowExperimental: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.rankings(horizon, allowExperimental),
    queryFn: ({ signal }) =>
      runTool(
        api,
        "get_stock_rankings",
        { horizon, allow_experimental: allowExperimental },
        stockRankings,
        { signal },
      ),
    staleTime: MINUTE,
    refetchInterval: untilSaved,
  });
};

export const useStockForecast = (instrumentId: string, horizon: number) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.forecast(instrumentId, horizon),
    queryFn: ({ signal }) =>
      runTool(api, "get_stock_forecast", { instrument_id: instrumentId, horizon }, stockForecasts, {
        signal,
      }),
    staleTime: MINUTE,
    refetchInterval: untilSaved,
  });
};

export const usePredictionModels = (horizon: number) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.models(horizon),
    queryFn: ({ signal }) =>
      runTool(api, "list_prediction_models", { horizon }, predictionModels, { signal }),
    staleTime: MINUTE,
  });
};

export const useForecastScores = (horizon: number, isSample: boolean) => {
  const api = useApi();
  return useQuery({
    queryKey: keys.scores(horizon, isSample),
    queryFn: ({ signal }) =>
      runTool(
        api,
        "get_forecast_scorecard",
        // Without a decision, the ones that the ranking left out count too.
        { horizon_sessions: horizon, is_sample: isSample, decision: null },
        forecastScorecard,
        { signal },
      ),
    staleTime: MINUTE,
  });
};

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

/** A tool that changes alerts or notifications. Both lists are read again after it. */
const useAlertTool = <Args>(name: string, toArgs: (args: Args) => object) => {
  const api = useApi();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (args: Args) => api.runTool(name, toArgs(args)),
    onSettled: () => client.invalidateQueries({ queryKey: ["alerts"] }),
  });
};

export const useCreateAlert = () => useAlertTool("create_alert", (alert: NewAlert) => alert);

export const useSetAlertEnabled = () =>
  useAlertTool("set_alert_enabled", (alert: { id: string; enabled: boolean }) => ({
    alert_id: alert.id,
    enabled: alert.enabled,
  }));

export const useDeleteAlert = () =>
  useAlertTool("delete_alert", (id: string) => ({ alert_id: id }));

export const useMarkRead = () =>
  useAlertTool("mark_notifications_read", (ids: string[]) => ({ notification_ids: ids }));
