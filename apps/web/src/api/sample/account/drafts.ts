import { ApiError } from "../../client";
import { readDraft } from "../../order-draft";
import type { OrderDraft, OrderView } from "../../types";
import { newId } from "../ids";
import { toMoney } from "../money";
import { JsonStore } from "../storage";
import type { PaperAccount } from "./paper-account";

export const DRAFT_LIFE_MS = 5 * 60_000;
const MAX_DRAFTS = 20;

const areDrafts = (value: unknown): value is OrderDraft[] =>
  Array.isArray(value) && value.every((item) => readDraft(item) !== null);

/** Orders that the chat prepared, each waiting a few minutes for a person to confirm it. */
export class OrderDrafts {
  private readonly account: PaperAccount;
  private readonly store: JsonStore<OrderDraft[]>;
  private readonly now: () => number;
  private items: OrderDraft[];

  constructor(account: PaperAccount, storage: Storage | null, now: () => number) {
    this.account = account;
    this.store = new JsonStore(storage, "harness.sample.drafts", 1, areDrafts);
    this.now = now;
    this.items = this.store.load() ?? [];
  }

  /** Checks the order as the account would, and changes nothing in the account. */
  create(ticket: OrderDraft["ticket"]): OrderDraft {
    const { value, charges } = this.account.estimate(ticket);
    const draft: OrderDraft = {
      id: newId("draft"),
      ticket,
      estimated_value: toMoney(value),
      estimated_charges: toMoney(charges),
      expires_at: new Date(this.now() + DRAFT_LIFE_MS).toISOString(),
    };
    this.items = [draft, ...this.items].slice(0, MAX_DRAFTS);
    this.store.save(this.items);
    return draft;
  }

  dismiss(id: string): void {
    this.items = this.items.filter((item) => item.id !== id);
    this.store.save(this.items);
  }

  /** The draft's id is the order's `client_order_id`, so a draft becomes at most one order. */
  confirm(id: string): OrderView {
    const placed = this.account.placedAs(id);
    if (placed) return placed;
    const draft = this.items.find((item) => item.id === id);
    if (!draft) throw new ApiError("draft_not_found", "There is no such order draft.", 404);
    if (Date.parse(draft.expires_at) <= this.now()) {
      throw new ApiError("draft_expired", "This order draft has expired.", 410);
    }
    return this.account.place({ ...draft.ticket, client_order_id: id }, "draft.confirm");
  }
}
