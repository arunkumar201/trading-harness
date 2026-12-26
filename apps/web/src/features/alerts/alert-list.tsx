import { BellIcon, BellRingIcon, RotateCcwIcon, Trash2Icon } from "lucide-react";
import { memo, useState } from "react";

import { Button } from "@/components/ui/button";
import { useDisplay } from "@/lib/display";
import { formatDateTime, formatInr } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { useFeed, useWatchSymbols } from "@/live/hooks";

import { useAlerts, type Alert } from "./alert-store";
import { ruleText, whyNotNow } from "./conditions";

export function AlertList({ alerts }: { alerts: readonly Alert[] }) {
  // Setting an alert again needs the price now, so triggered symbols stay on the stream too.
  useWatchSymbols([...new Set(alerts.map((alert) => alert.symbol))].sort());
  return (
    <ul aria-label="Alerts">
      {alerts.map((alert) => (
        <AlertRow key={alert.id} alert={alert} />
      ))}
    </ul>
  );
}

const AlertRow = memo(function AlertRow({ alert }: { alert: Alert }) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  const { quotes } = useFeed();
  const rearm = useAlerts((state) => state.rearm);
  const remove = useAlerts((state) => state.remove);
  const [problem, setProblem] = useState<string | null>(null);
  const { symbol, triggered } = alert;
  const name = `${labelOf(symbol)}, ${ruleText(alert)}`;
  const Icon = triggered ? BellRingIcon : BellIcon;

  return (
    <li className="border-b px-2.5 py-1.5">
      <div className="flex items-center gap-2">
        <Icon
          aria-hidden
          className={triggered ? "size-4 text-primary" : "size-4 text-muted-foreground"}
        />
        <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
          <p>
            <span className="font-medium">{labelOf(symbol)}</span> {ruleText(alert)}
          </p>
          <p className="text-xs text-muted-foreground @lg:ml-auto">
            {triggered
              ? `Triggered ${formatDateTime(triggered.at)} at ${formatInr(triggered.price)}`
              : "Waiting"}
          </p>
        </div>
        {triggered && (
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Set again: ${name}`}
            title="Set again"
            onClick={() => {
              const reason = whyNotNow(alert, quotes.get(symbol));
              setProblem(reason);
              if (!reason) rearm(alert.id);
            }}
          >
            <RotateCcwIcon />
          </Button>
        )}
        <Button
          variant="ghost"
          size="icon-xs"
          aria-label={`Delete: ${name}`}
          title="Delete"
          onClick={() => remove(alert.id)}
        >
          <Trash2Icon />
        </Button>
      </div>
      {problem && triggered && (
        <p role="alert" className="mt-1 text-xs text-destructive">
          {problem}
        </p>
      )}
    </li>
  );
});
