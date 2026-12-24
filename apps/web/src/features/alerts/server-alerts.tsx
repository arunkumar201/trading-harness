import { useApi } from "@/api/context";
import { errorMessage } from "@/api/client";
import { useRefusal } from "@/api/roles";
import { useServices } from "@/api/queries";
import { useCreateAlert } from "@/api/tool-queries";
import { SampleBadge } from "@/components/sample-badge";
import { useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { AlertForm } from "./alert-form";
import { AlertList } from "./alert-list";
import { useAlerts } from "./alert-store";
import { NotifyToggle } from "./notify-toggle";
import { ServerAlertList } from "./server-alert-list";
import { NotificationList } from "./server-notifications";
import { PRICE_CHOICES, readAlert, serverChoices, startLevel } from "./server-rules";
import { useAlertSeed } from "./use-alert-seed";

/** Alerts that the backend keeps and checks. */
export function ServerAlerts() {
  const isSample = useApi().kind === "sample";
  const symbol = usePreferences((state) => state.symbol);
  const { key } = useAlertSeed(symbol);
  const inBrowser = useAlerts((state) => state.alerts);
  useWatchSymbols([symbol]);

  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* A new key fills the form in again for another symbol or a new request. */}
        <NewAlertForm key={key} symbol={symbol} />
        <div className="@2xl:grid @2xl:grid-cols-2 @2xl:divide-x">
          <section aria-label="Your alerts">
            <ServerAlertList />
            {inBrowser.length > 0 && (
              <>
                <h3 className="px-2.5 pt-3 pb-1 font-medium">Still in this browser</h3>
                <p className="px-2.5 pb-1 text-xs text-muted-foreground">
                  Set before the server could keep alerts. These are checked only while this page is
                  open.
                </p>
                <AlertList alerts={inBrowser} />
              </>
            )}
          </section>
          <NotificationList />
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border-t px-2.5 py-1.5 text-xs text-muted-foreground">
        {isSample ? (
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <SampleBadge />
            <p>
              These alerts watch simulated prices, and only while this page is open. Alerts on
              volume, indicators, news, forecasts and losses need the server.
            </p>
          </div>
        ) : (
          <p>These alerts are checked on the server, also while this page is closed.</p>
        )}
        <NotifyToggle />
      </div>
    </div>
  );
}

function NewAlertForm({ symbol }: { symbol: string }) {
  const isSample = useApi().kind === "sample";
  const { mutate, isPending, error, reset } = useCreateAlert();
  const { seed } = useAlertSeed(symbol);
  const refusal = useRefusal("trader", "Setting an alert");
  const services = useServices().data?.services;
  return (
    <AlertForm
      symbol={symbol}
      choices={isSample ? PRICE_CHOICES : serverChoices(symbol, services)}
      startLevel={startLevel}
      seed={seed}
      adding={isPending}
      refusal={refusal}
      failure={error && errorMessage(error)}
      onAdd={(condition, input, quote) => {
        reset();
        const alert = readAlert(symbol, condition, input, quote);
        if ("field" in alert) return alert;
        mutate(alert);
        return null;
      }}
    />
  );
}
