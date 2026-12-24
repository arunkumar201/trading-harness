import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { Quote } from "@/api/types";
import { belongsToPerson, keptForPerson } from "@/lib/belongings";
import { newUuid } from "@/lib/uuid";

import type { AlertRule } from "./conditions";

export interface Alert extends AlertRule {
  id: string;
  /** Null while the alert is waiting. */
  triggered: { at: number; price: number } | null;
}

interface AlertState {
  /** Newest first. */
  alerts: Alert[];
  /** The person asked for browser notifications. The browser's own permission is checked as well. */
  notify: boolean;
  add: (rule: AlertRule) => void;
  remove: (id: string) => void;
  rearm: (id: string) => void;
  trigger: (id: string, quote: Quote) => void;
  setNotify: (notify: boolean) => void;
}

export const ALERTS_KEY = "harness.alerts";

/** Alerts live in this browser when the backend can't keep and check them. */
export const useAlerts = create<AlertState>()(
  persist(
    (set) => {
      const update = (id: string, triggered: Alert["triggered"]) =>
        set(({ alerts }) => ({
          alerts: alerts.map((alert) => (alert.id === id ? { ...alert, triggered } : alert)),
        }));
      return {
        alerts: [],
        notify: false,
        add: (rule) =>
          set(({ alerts }) => ({
            alerts: [{ ...rule, id: newUuid(), triggered: null }, ...alerts],
          })),
        remove: (id) =>
          set(({ alerts }) => ({ alerts: alerts.filter((alert) => alert.id !== id) })),
        rearm: (id) => update(id, null),
        trigger: (id, quote) => update(id, { at: quote.time, price: quote.last }),
        setNotify: (notify) => set({ notify }),
      };
    },
    { name: ALERTS_KEY, version: 1, storage: keptForPerson() },
  ),
);
belongsToPerson(useAlerts);

/** The symbols that need live prices, as one string so it only changes when the list does. */
export const selectWaitingSymbols = ({ alerts }: AlertState): string =>
  [...new Set(alerts.filter((alert) => !alert.triggered).map((alert) => alert.symbol))]
    .sort()
    .join(",");
