import type { AuditEntry, AuditOrder, AuditPage } from "../../types";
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

  page(before: number | null): AuditPage {
    const older = this.entries.filter(({ seq }) => before === null || seq < before);
    const entries = older.slice(0, PAGE);
    return { entries, next: older.length > PAGE ? (entries.at(-1)?.seq ?? null) : null };
  }
}
