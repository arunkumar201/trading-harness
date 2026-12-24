import { EmptyState } from "@/components/panel-states";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { AlertForm, PERCENT, PRICE } from "./alert-form";
import { AlertList } from "./alert-list";
import { useAlerts } from "./alert-store";
import {
  CONDITION_LABEL,
  isPriceCondition,
  measure,
  parseLevel,
  whyNotNow,
  type Condition,
} from "./conditions";
import { NotifyToggle } from "./notify-toggle";
import { useAlertSeed } from "./use-alert-seed";

const choice = (id: Condition) => ({
  id,
  label: CONDITION_LABEL[id],
  level: isPriceCondition(id) ? PRICE : PERCENT,
});
const CHOICES = [
  choice("price_above"),
  choice("price_below"),
  choice("change_above"),
  choice("change_below"),
] as const;

const wrong = (message: string) => ({ field: "level", message }) as const;

/** Alerts for a backend that can't keep them. */
export function BrowserAlerts() {
  const symbol = usePreferences((state) => state.symbol);
  const { alerts, add } = useAlerts();
  const { seed, key } = useAlertSeed(symbol);
  useWatchSymbols([symbol]);

  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <AlertForm
        // A new key fills the form in again for another symbol or a new request.
        key={key}
        symbol={symbol}
        seed={seed}
        choices={CHOICES}
        startLevel={(condition, quote) => measure(condition, quote)?.toFixed(2) ?? ""}
        onAdd={(condition, { level: text }, quote) => {
          const level = parseLevel(condition, text);
          if (level === null) {
            return wrong(
              isPriceCondition(condition)
                ? "Enter a price above 0."
                : "Enter a percentage, for example 2 or -1.5.",
            );
          }
          const rule = { symbol, condition, level };
          const problem = whyNotNow(rule, quote);
          if (problem) return wrong(problem);
          add(rule);
          return null;
        }}
      />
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
        <p>
          The server can&apos;t keep alerts now, so they are kept in this browser and checked only
          while this page is open. Close it and they stop. Alerts on volume, indicators, news,
          forecasts and losses need a server with live prices.
        </p>
        <SamplePricesBadge />
        <NotifyToggle />
      </div>
    </div>
  );
}
