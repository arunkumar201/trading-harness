import { isTriggerMet } from "@/lib/alert-trigger";
import { formatDateTime, formatInr, formatPercent } from "@/lib/format";
import { tickerOf, toKey } from "@/lib/instrument";

import { ApiError } from "../../client";
import type { NewAlert, Quote, ToolResult } from "../../types";
import { newId } from "../ids";
import type { SampleMarket } from "../market/market";
import { isRecord, JsonStore } from "../storage";

/**
 * Alerts in the shape of packages/monitoring, checked against the simulated prices. It knows price
 * level and percent move alerts that fire once. Unlike the service, a sample price ends an alert,
 * because here there are no real prices to wait for.
 */

/** A saved alert, field for field as the service sends it. Decimals are text there. */
interface SavedAlert {
  id: string;
  status: "active" | "paused" | "done";
  created_at: string;
  name: string;
  instrument_id: string;
  trigger:
    | { kind: "price_level"; side: "above" | "below"; level: string; rearm_pct: string }
    | {
        kind: "percent_move";
        direction: "up" | "down" | "either";
        pct: string;
        window_seconds: null;
      };
  severity: "info";
  channels: string[];
  repeat: "once";
  cooldown_seconds: number;
  fire_if_already_true: boolean;
  expires_at: null;
}

interface SavedNotification {
  seq: number;
  id: string;
  kind: "alert";
  title: string;
  body: string;
  severity: "info";
  instrument_id: string;
  ref_id: string;
  is_sample: true;
  created_at: string;
  read_at: string | null;
}

/** Both newest first. */
interface State {
  alerts: SavedAlert[];
  notifications: SavedNotification[];
}

const MAX_NOTIFICATIONS = 200;

const isState = (value: unknown): value is State =>
  isRecord(value) && Array.isArray(value["alerts"]) && Array.isArray(value["notifications"]);

const plainTrigger = (trigger: SavedAlert["trigger"]): NewAlert["trigger"] =>
  trigger.kind === "price_level"
    ? { kind: trigger.kind, side: trigger.side, level: Number(trigger.level) }
    : { kind: trigger.kind, direction: trigger.direction, pct: Number(trigger.pct) };

function whatHappened(trigger: NewAlert["trigger"], { last, prev_close }: Quote): string {
  if (trigger.kind === "price_level") {
    return `is at ${formatInr(last)}, at or ${trigger.side} ${formatInr(trigger.level)}`;
  }
  const move = (last / prev_close - 1) * 100;
  const size = formatPercent(Math.abs(move), { signed: false });
  const way = move > 0 ? "up" : "down";
  return `is ${way} ${size} from the previous close, at ${formatInr(last)}`;
}

const count = (items: readonly unknown[], one: string): string =>
  `${items.length} ${one}${items.length === 1 ? "" : "s"}.`;

export class SampleMonitoring {
  private readonly market: SampleMarket;
  private readonly now: () => number;
  private readonly store: JsonStore<State>;
  private state: State;

  constructor(market: SampleMarket, storage: Storage | null, now: () => number) {
    this.market = market;
    this.now = now;
    this.store = new JsonStore(storage, "harness.sample.monitoring", 1, isState);
    this.state = this.store.load() ?? { alerts: [], notifications: [] };
  }

  create(alert: NewAlert): ToolResult {
    const key = toKey(alert.instrument_id);
    if (!this.market.has(key)) throw refused(`${key} is not in the sample market.`);
    const { trigger } = alert;
    const saved: SavedAlert = {
      id: newId("sample-alert"),
      status: "active",
      created_at: this.time(),
      name: alert.name,
      instrument_id: alert.instrument_id,
      trigger:
        trigger.kind === "price_level"
          ? { ...trigger, level: String(trigger.level), rearm_pct: "0.1" }
          : { ...trigger, pct: String(trigger.pct), window_seconds: null },
      severity: "info",
      channels: ["in_app"],
      repeat: "once",
      cooldown_seconds: 0,
      fire_if_already_true: true,
      expires_at: null,
    };
    this.save({ alerts: [saved, ...this.state.alerts] });
    return this.result(`The alert “${saved.name}” is on.`, { alert: saved });
  }

  list(): ToolResult {
    const { alerts } = this.state;
    return this.result(count(alerts, "alert"), { alerts });
  }

  setEnabled({ alert_id, enabled }: { alert_id: string; enabled: boolean }): ToolResult {
    const before = this.require(alert_id);
    // As in the service, pausing leaves a finished alert as it is.
    const paused = before.status === "active" ? "paused" : before.status;
    const alert: SavedAlert = { ...before, status: enabled ? "active" : paused };
    this.replace(alert);
    return this.result(`The alert “${alert.name}” is ${alert.status}.`, { alert });
  }

  delete({ alert_id }: { alert_id: string }): ToolResult {
    const { name } = this.require(alert_id);
    this.save({ alerts: this.state.alerts.filter(({ id }) => id !== alert_id) });
    return this.result(`The alert “${name}” is deleted.`, {});
  }

  notifications(): ToolResult {
    const { notifications } = this.state;
    const unread = notifications.filter(({ read_at }) => read_at === null).length;
    return this.result(count(notifications, "notification"), { notifications, unread });
  }

  markRead({ notification_ids }: { notification_ids: string[] }): ToolResult {
    const ids = new Set(notification_ids);
    const read_at = this.time();
    let changed = 0;
    const notifications = this.state.notifications.map((item) => {
      if (item.read_at !== null || !ids.has(item.id)) return item;
      changed += 1;
      return { ...item, read_at };
    });
    this.save({ notifications });
    return this.result(`Marked ${changed} as read.`, { changed });
  }

  /** Fires every active alert that the prices now make true. */
  onPrices(): void {
    for (const alert of this.state.alerts) {
      const key = toKey(alert.instrument_id);
      if (alert.status !== "active" || !this.market.has(key)) continue;
      const quote = this.market.quote(key);
      const trigger = plainTrigger(alert.trigger);
      if (isTriggerMet(trigger, quote)) this.fire(alert, trigger, quote);
    }
  }

  private fire(alert: SavedAlert, trigger: NewAlert["trigger"], quote: Quote): void {
    const { notifications } = this.state;
    const notification: SavedNotification = {
      seq: (notifications[0]?.seq ?? 0) + 1,
      id: newId("sample-notification"),
      kind: "alert",
      title: `[SAMPLE] ${tickerOf(alert.instrument_id)} ${whatHappened(trigger, quote)}`,
      body: `Price time: ${formatDateTime(quote.time, { zoneName: true })}. Source: sample market.\nAlert: ${alert.name}`,
      severity: "info",
      instrument_id: alert.instrument_id,
      ref_id: alert.id,
      is_sample: true,
      created_at: this.time(),
      read_at: null,
    };
    this.save({ notifications: [notification, ...notifications].slice(0, MAX_NOTIFICATIONS) });
    this.replace({ ...alert, status: "done" });
  }

  private require(id: string): SavedAlert {
    const found = this.state.alerts.find((alert) => alert.id === id);
    if (!found) throw refused(`No alert ${id}.`);
    return found;
  }

  private replace(alert: SavedAlert): void {
    this.save({ alerts: this.state.alerts.map((item) => (item.id === alert.id ? alert : item)) });
  }

  private save(changes: Partial<State>): void {
    this.state = { ...this.state, ...changes };
    this.store.save(this.state);
  }

  private time(): string {
    return new Date(this.now()).toISOString();
  }

  private result(summary: string, data: Record<string, unknown>): ToolResult {
    return {
      summary,
      data: structuredClone(data),
      source: "harness-monitoring",
      as_of: this.time(),
      synthetic: true,
    };
  }
}

const refused = (message: string): ApiError => new ApiError("tool_error", message, 400);
