import type {
  AccountSnapshot,
  AuditOrder,
  Money,
  OrderChange,
  OrderDraft,
  OrderPage,
  OrderTicket,
  OrderView,
  PaperPerformance,
  RiskData,
  Side,
  TradingState,
} from "../../types";
import { ApiError } from "../../client";
import { formatInrWhole } from "@/lib/format";
import { toNumber } from "@/lib/money";
import { toPaise } from "../money";
import type { JsonStore } from "../storage";
import { fillPrice } from "./fills";
import {
  applyFill,
  costToBuy,
  equityAt,
  freeCash,
  isWaiting,
  type PriceSource,
  recordCloses,
} from "./ledger";
import { performanceView } from "./performance";
import { riskView } from "./risk";
import { referencePrice, refusal } from "./rules";
import { LIMITS, type AccountState, type StoredOrder } from "./state";
import { accountView, orderView } from "./view";

const MAX_ORDERS = 500;
/** How many orders a page of the history holds. */
const PAGE = 100;

/** Hears of each change and the orders it is about. `actor` is left out for what the person did. */
type Log = (
  action: string,
  reason: string | null,
  orders?: readonly AuditOrder[],
  actor?: string,
) => void;

/** A refused order may hold any number, and only whole paise can be saved. */
function inPaise(value: Money | null): number | null {
  const paise = toPaise(toNumber(value) ?? Number.NaN);
  return Number.isSafeInteger(paise) ? paise : null;
}

/** The paper account: checks orders, fills them as prices move, and keeps the books. */
export class PaperAccount {
  private readonly prices: PriceSource;
  private readonly store: JsonStore<AccountState>;
  private readonly now: () => number;
  private readonly state: AccountState;
  private readonly log: Log;

  constructor(
    prices: PriceSource,
    store: JsonStore<AccountState>,
    now: () => number,
    state: AccountState,
    log: Log = () => {},
  ) {
    this.prices = prices;
    this.store = store;
    this.now = now;
    this.state = state;
    this.log = log;
    this.onPrices();
    this.save();
  }

  snapshot(): AccountSnapshot {
    return accountView(this.state, this.prices);
  }

  risk(): RiskData {
    return riskView(this.state, this.prices);
  }

  performance(index: readonly { date: string; value: number }[]): PaperPerformance {
    return performanceView(this.state, this.prices, index);
  }

  /** Newest first. `cursor` is the last order of the page above. */
  orders(cursor: string | null): OrderPage {
    const { orders } = this.state;
    const last = cursor === null ? -1 : orders.findIndex(({ id }) => id === cursor);
    if (cursor !== null && last < 0) {
      throw new ApiError("invalid_request", "There is no such cursor.", 422);
    }
    const page = orders.slice(last + 1, last + 1 + PAGE);
    const more = last + 1 + PAGE < orders.length;
    return { orders: page.map(orderView), next_cursor: more ? (page.at(-1)?.id ?? null) : null };
  }

  /** The same `client_order_id` gives back the first order, so a retry can't buy twice. */
  place(ticket: OrderTicket, action = "order.place"): OrderView {
    const known = ticket.client_order_id ? this.placedAs(ticket.client_order_id) : null;
    if (known) return known;

    const reason = refusal(this.state, ticket, this.prices);
    const order = this.record(ticket, reason);
    this.log(action, reason, [order]);
    if (reason === null) {
      this.tryFill(order);
      this.checkDailyLoss();
    }
    this.save();
    return orderView(order);
  }

  /** The order that was placed with this `client_order_id`. */
  placedAs(clientOrderId: string): OrderView | null {
    const order = this.state.orders.find((item) => item.clientOrderId === clientOrderId);
    return order ? orderView(order) : null;
  }

  /** What an order would come to now, in paise. Throws the reason when it would be refused. */
  estimate(order: OrderDraft["ticket"]): { value: number; charges: number } {
    const reason = refusal(this.state, order, this.prices);
    if (reason !== null) throw new ApiError("order_refused", reason, 400);
    const price = referencePrice(order, this.prices);
    // Filled on a copy, so the estimate charges exactly what the order would.
    const charges = applyFill(
      structuredClone(this.state),
      { ...order, price },
      this.prices.session,
    );
    return { value: price * order.quantity, charges };
  }

  private waiting(id: string): StoredOrder {
    const order = this.state.orders.find((item) => item.id === id);
    if (!order) throw new ApiError("order_not_found", `There is no order ${id}.`, 404);
    if (!isWaiting(order)) {
      throw new ApiError("order_not_open", `Order ${id} is no longer waiting.`, 409);
    }
    return order;
  }

  /** Every check of a new order again, without counting this one twice. */
  modify(id: string, change: OrderChange): OrderView {
    const order = this.waiting(id);
    const now = orderView(order);
    if (order.triggered && change.trigger_price !== undefined) {
      throw new ApiError("conflict", "That order has already been triggered.", 409);
    }
    const wanted = {
      symbol: now.symbol,
      side: now.side,
      quantity: change.quantity ?? now.quantity,
      // Once triggered, only the limit price counts.
      order_type: order.triggered ? (order.type === "SL" ? "LIMIT" : "MARKET") : now.order_type,
      price: change.price ?? now.price,
      trigger_price: order.triggered ? null : (change.trigger_price ?? now.trigger_price),
    } as const;
    const others = { ...this.state, orders: this.state.orders.filter((item) => item !== order) };
    const reason = refusal(others, wanted, this.prices);
    if (reason !== null) {
      throw new ApiError("conflict", `${reason} The order waits as it was.`, 409);
    }
    order.quantity = wanted.quantity;
    order.price = inPaise(wanted.price);
    if (!order.triggered) order.trigger = inPaise(wanted.trigger_price);
    this.log("order.modify", null, [order]);
    this.tryFill(order);
    this.checkDailyLoss();
    this.save();
    return orderView(order);
  }

  cancel(id: string): OrderView {
    const order = this.waiting(id);
    order.status = "CANCELLED";
    order.reason = "You cancelled it.";
    this.log("order.cancel", order.reason, [order]);
    this.save();
    return orderView(order);
  }

  setKillSwitch(engaged: boolean, reason: string): AccountSnapshot {
    const why = reason.trim() || "Turned on by hand.";
    this.log(engaged ? "trading.halted" : "trading.active", why);
    if (engaged) this.engageKillSwitch(why);
    else {
      this.state.kill = { engaged: false, reason: null };
      this.state.onlySells = null;
      // Turning it off does not undo a day's loss, so past the limit it goes straight back on.
      this.checkDailyLoss();
    }
    this.save();
    return this.snapshot();
  }

  /** "REDUCING" goes on from a stop too, also after a day's loss: a sell only makes risk smaller. */
  setTradingState(to: TradingState, reason: string): AccountSnapshot {
    if (to !== "REDUCING") return this.setKillSwitch(to === "HALTED", reason);
    this.log("trading.reducing", reason);
    this.state.kill = { engaged: false, reason: null };
    this.state.onlySells = reason;
    this.cancelWaiting("Cancelled because only sells are allowed now.", "BUY");
    this.save();
    return this.snapshot();
  }

  /** Call on every change of price. */
  onPrices(): void {
    const { state, prices } = this;
    const newSession = state.dayStart.session !== prices.session;
    if (newSession) {
      recordCloses(state, prices);
      state.dayStart = {
        session: prices.session,
        equity: equityAt(state, (symbol) => prices.previousClose(symbol)),
      };
    }
    // Oldest first, so an earlier order is not overtaken by a later one.
    const waiting = state.orders.filter(isWaiting).toReversed();
    const changed = waiting.filter((order) => this.tryFill(order));
    if (changed.length) this.log("account.refresh", null, changed, "system");
    const stopped = this.checkDailyLoss();
    if (newSession || stopped || changed.length) this.save();
  }

  private record(ticket: OrderTicket, refused: string | null): StoredOrder {
    const { state } = this;
    const order: StoredOrder = {
      id: `S-${state.nextOrder}`,
      clientOrderId: ticket.client_order_id,
      symbol: ticket.symbol,
      side: ticket.side,
      quantity: Number.isFinite(ticket.quantity) ? ticket.quantity : 0,
      filled: 0,
      type: ticket.order_type,
      price: inPaise(ticket.price),
      trigger: inPaise(ticket.trigger_price),
      triggered: false,
      status: refused === null ? "OPEN" : "REJECTED",
      averagePrice: null,
      charges: 0,
      reason: refused,
      placedAt: new Date(this.now()).toISOString(),
    };
    state.nextOrder += 1;
    state.orders.unshift(order);
    if (state.orders.length > MAX_ORDERS) {
      state.orders = state.orders.filter((item, i) => i < MAX_ORDERS || isWaiting(item));
    }
    return order;
  }

  /** True when the order changed in any way. */
  private tryFill(order: StoredOrder): boolean {
    const wasTriggered = order.triggered;
    const { session } = this.prices;
    const price = fillPrice(order, this.prices.last(order.symbol));
    if (price === null) return order.triggered !== wasTriggered;
    // An SL-M order can fill above its trigger, so what was set aside for it may be too little.
    if (
      order.side === "BUY" &&
      costToBuy(order.symbol, price, order.quantity, session) > freeCash(this.state, session, order)
    ) {
      order.status = "REJECTED";
      order.reason = "The price moved past the trigger and there was not enough free cash.";
      return true;
    }
    order.charges = applyFill(this.state, { ...order, price }, session);
    order.averagePrice = price;
    order.filled = order.quantity;
    order.status = "COMPLETE";
    order.filledAt = new Date(this.now()).toISOString();
    return true;
  }

  private checkDailyLoss(): boolean {
    const { state, prices } = this;
    // With only sells left there is nothing more to stop, and those must stay possible.
    if (state.kill.engaged || (state.onlySells ?? null) !== null) return false;
    const loss = state.dayStart.equity - equityAt(state, (symbol) => prices.last(symbol));
    if (loss < LIMITS.max_daily_loss * 100) return false;
    const why = `Today's loss reached the limit of ${formatInrWhole(LIMITS.max_daily_loss)}.`;
    this.engageKillSwitch(why);
    this.log("trading.halted", why, [], "system");
    return true;
  }

  private engageKillSwitch(reason: string): void {
    this.state.kill = { engaged: true, reason };
    this.state.onlySells = null;
    this.cancelWaiting("Cancelled by the kill switch.");
  }

  private cancelWaiting(reason: string, side?: Side): void {
    for (const order of this.state.orders.filter(isWaiting)) {
      if (side && order.side !== side) continue;
      order.status = "CANCELLED";
      order.reason = reason;
    }
  }

  private save(): void {
    this.store.save(this.state);
  }
}
