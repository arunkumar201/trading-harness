import { csvTime } from "@/lib/csv";
import { IST } from "@/lib/display";

import type { AuditEntry, AuditFilter, AuditKind, AuditOrder, AuditPage } from "../../types";
import { isRecord, JsonStore } from "../storage";

const KEPT = 1000;
const PAGE = 100;

const isEntry = (value: unknown): boolean =>
  isRecord(value) &&
  Number.isSafeInteger(value["seq"]) &&
  [value["at"], value["actor"], value["action"]].every((item) => typeof item === "string") &&
  (value["reason"] === null || typeof value["reason"] === "string") &&
  Array.isArray(value["orders"]);

const areEntries = (value: unknown): value is AuditEntry[] =>
  Array.isArray(value) && value.every(isEntry);

/** The sample has no users, so an action of the account itself is always the app's own. */
const KIND_OF: Partial<Record<string, AuditKind>> = {
  order: "orders",
  draft: "orders",
  trading: "safety",
  limits: "safety",
  session: "people",
  user: "people",
};
const kindOf = (action: string): AuditKind => KIND_OF[action.split(".")[0] ?? ""] ?? "system";

/** What was done to the sample account. Unlike the real log, this one is not protected. */
export class SampleAudit {
  private readonly store: JsonStore<AuditEntry[]>;
  private readonly now: () => number;
  private entries: AuditEntry[];

  constructor(storage: Storage | null, now: () => number) {
    this.store = new JsonStore(storage, "harness.sample.audit", 1, areEntries);
    this.now = now;
    this.entries = this.store.load() ?? [];
  }

  add(
    action: string,
    reason: string | null,
    orders: readonly AuditOrder[] = [],
    actor = "local",
  ): void {
    const entry: AuditEntry = {
      seq: (this.entries[0]?.seq ?? 0) + 1,
      at: new Date(this.now()).toISOString(),
      actor,
      action,
      reason,
      limits_version: 1,
      trace_id: null,
      orders: orders.map(({ id, symbol, side, quantity }) => ({ id, symbol, side, quantity })),
    };
    this.entries = [entry, ...this.entries].slice(0, KEPT);
    this.store.save(this.entries);
  }

  page(
    before: number | null,
    { person = "", since = "", until = "", kind }: AuditFilter = {},
  ): AuditPage {
    const name = person.trim().toLowerCase();
    const older = this.entries.filter(({ seq, at, actor, action }) => {
      const day = csvTime(at, IST).slice(0, 10);
      return (
        (before === null || seq < before) &&
        // The sample has one person and no names, so a name finds only what the log calls them.
        actor.startsWith(name) &&
        (!kind || kindOf(action) === kind) &&
        (!since || day >= since) &&
        (!until || day <= until)
      );
    });
    const entries = older.slice(0, PAGE);
    return { entries, next: older.length > PAGE ? (entries.at(-1)?.seq ?? null) : null };
  }
}
