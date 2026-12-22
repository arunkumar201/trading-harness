import { lazy } from "react";

import { useHasServerAlerts } from "@/api/tool-queries";
import { ErrorState, LoadingState } from "@/components/panel-states";

import { BrowserAlerts } from "./browser-alerts";

const ServerAlerts = lazy(async () => ({
  default: (await import("./server-alerts")).ServerAlerts,
}));

/** The backend keeps the alerts when it can. Otherwise this browser does. */
export function AlertsPanel() {
  const { data: onServer, error, refetch } = useHasServerAlerts();
  if (onServer === undefined) {
    // Guessing "this browser" here would hide the alerts that the backend keeps.
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading alerts" />
    );
  }
  return onServer ? <ServerAlerts /> : <BrowserAlerts />;
}
