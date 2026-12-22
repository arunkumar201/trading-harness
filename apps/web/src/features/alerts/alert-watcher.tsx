import { useEffect } from "react";
import { toast } from "sonner";

import type { Quote } from "@/api/types";
import { formatPrice, formatTime } from "@/lib/format";
import { useFeed, useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { ALERTS_KEY, selectWaitingSymbols, useAlerts } from "./alert-store";
import { firedText, isMet } from "./conditions";
import { NotificationWatcher, TOAST_MS } from "./notification-watcher";
import { showNotification } from "./notify";

/** Fires every waiting alert that this quote makes true. The store says what still waits. */
function check(quote: Quote): void {
  for (const alert of useAlerts.getState().alerts) {
    if (alert.triggered || alert.symbol !== quote.symbol || !isMet(alert, quote)) continue;
    const { trigger, notify } = useAlerts.getState();
    trigger(alert.id, quote);
    const title = firedText(alert);
    const description = `Price ₹${formatPrice(quote.last)} at ${formatTime(quote.time)}`;
    toast(title, {
      id: alert.id,
      description,
      duration: TOAST_MS,
      action: {
        label: "Show chart",
        onClick: () => usePreferences.getState().setSymbol(alert.symbol),
      },
    });
    if (notify) showNotification(title, description, alert.id);
  }
}

/** Shows nothing itself. Mount it once, so alerts work whichever panel is open. */
export function AlertWatcher() {
  const { quotes } = useFeed();
  const waiting = useAlerts(selectWaitingSymbols);
  const symbols = waiting ? waiting.split(",") : [];
  useWatchSymbols(symbols);

  useEffect(() => {
    if (!waiting) return;
    // Prices that came in before this alert was watched count too.
    for (const symbol of waiting.split(",")) {
      const quote = quotes.get(symbol);
      if (quote) check(quote);
    }
    return quotes.subscribeRaw(check);
  }, [quotes, waiting]);

  useEffect(() => {
    // Another tab changed the alerts. Without this, the next change here would undo it.
    const onStorage = (event: StorageEvent) => {
      if (event.key === ALERTS_KEY) void useAlerts.persist.rehydrate();
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  return <NotificationWatcher />;
}
