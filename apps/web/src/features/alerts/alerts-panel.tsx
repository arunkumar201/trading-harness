import { EmptyState } from "@/components/panel-states";
import type { Quote } from "@/api/types";
import { useQuoteValue, useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { AlertList } from "./alert-list";
import { useAlerts } from "./alert-store";
import { CreateAlertForm } from "./create-alert-form";
import { NotifyToggle } from "./notify-toggle";

const selectHasPrice = (quote: Quote | undefined) => (quote ? "yes" : null);

export function AlertsPanel() {
  const symbol = usePreferences((state) => state.symbol);
  const alerts = useAlerts((state) => state.alerts);
  const hasPrice = useQuoteValue(symbol, selectHasPrice);
  useWatchSymbols([symbol]);

  return (
    <div className="@container flex h-full min-h-0 flex-col">
      {/* A new key fills the form in again: for another symbol, or once its first price is here. */}
      <CreateAlertForm key={`${symbol}:${hasPrice}`} symbol={symbol} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        {alerts.length ? (
          <AlertList alerts={alerts} />
        ) : (
          <EmptyState title="No alerts yet">
            Choose a condition above. You get a message when the price crosses it.
          </EmptyState>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-t px-2.5 py-1.5 text-xs text-muted-foreground">
        <p>Alerts are kept in this browser and checked only while this page is open.</p>
        <NotifyToggle />
      </div>
    </div>
  );
}
