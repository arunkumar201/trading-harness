import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { toast } from "sonner";

import { useAlertNotifications, useHasServerAlerts } from "@/api/tool-queries";
import type { AlertNotification } from "@/api/types";
import { toKey } from "@/lib/instrument";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { useAlerts } from "./alert-store";
import { showNotification } from "./notify";

export const TOAST_MS = 15_000;
/** A busy news alert can bring many at once. More than this become one toast. */
const MAX_TOASTS = 3;

function announce({ id, title, body, instrument_id }: AlertNotification): void {
  toast(title, {
    id,
    description: body,
    duration: TOAST_MS,
    ...(instrument_id && {
      action: {
        label: "Show chart",
        onClick: () => usePreferences.getState().setSymbol(toKey(instrument_id)),
      },
    }),
  });
  if (useAlerts.getState().notify) showNotification(title, body, id);
}

function announceMany(count: number): void {
  const title = `${count} new alert messages`;
  toast(title, {
    duration: TOAST_MS,
    action: { label: "Open", onClick: () => useIntents.getState().openPanel("alerts") },
  });
  if (useAlerts.getState().notify) showNotification(title, "", "harness.alerts");
}

/** Renders nothing. Says so when the backend has a new notification, whichever panel is open. */
export function NotificationWatcher() {
  const client = useQueryClient();
  const { data } = useAlertNotifications(useHasServerAlerts().data === true);
  /** The newest one seen. Null until the first list: those came before this page was open. */
  const lastSeq = useRef<number | null>(null);

  useEffect(() => {
    if (!data) return;
    const { notifications } = data.data;
    const before = lastSeq.current;
    lastSeq.current = Math.max(before ?? 0, ...notifications.map(({ seq }) => seq));
    if (before === null) return;
    const fresh = notifications.filter(({ seq, read_at }) => seq > before && !read_at);
    if (!fresh.length) return;
    if (fresh.length > MAX_TOASTS) announceMany(fresh.length);
    else for (const item of fresh.toReversed()) announce(item);
    // An alert that fired may have ended.
    void client.invalidateQueries({ queryKey: ["alerts", "list"] });
  }, [data, client]);

  return null;
}
