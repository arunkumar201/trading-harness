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

/** The backend sends a real hash. The page only passes it back, so the order's own text will do. */
const hashOf = ({
  symbol,
  side,
  quantity,
  order_type,
  price,
  trigger_price,
}: OrderDraft["ticket"]) =>
  JSON.stringify([symbol, side, quantity, order_type, price, trigger_price]);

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
      currency: "INR",
      estimated_value: toMoney(value),
      estimated_charges: toMoney(charges),
      draft_hash: hashOf(ticket),
      expires_at: new Date(this.now() + DRAFT_LIFE_MS).toISOString(),
    };
    this.items = [draft, ...this.items].slice(0, MAX_DRAFTS);
    this.store.save(this.items);
    return draft;
  }

  waiting(): OrderDraft[] {
    return this.items.filter(
      (item) => Date.parse(item.expires_at) > this.now() && !this.account.placedAs(item.id),
    );
  }

  dismiss(id: string): void {
    this.items = this.items.filter((item) => item.id !== id);
    this.store.save(this.items);
  }

  /** The draft's id is the order's `client_order_id`, so a draft becomes at most one order. */
  confirm(id: string, draftHash: string): OrderView {
    const placed = this.account.placedAs(id);
    if (placed) return placed;
    const draft = this.items.find((item) => item.id === id);
    if (!draft) throw new ApiError("draft_not_found", "There is no such order draft.", 404);
    if (Date.parse(draft.expires_at) <= this.now()) {
      throw new ApiError("draft_expired", "This order draft has expired.", 410);
    }
    if (hashOf(draft.ticket) !== draftHash) {
      throw new ApiError("draft_changed", "This draft is not the order you were shown.", 409);
    }
    return this.account.place({ ...draft.ticket, client_order_id: id }, "draft.confirm");
  }
}
