import type { AccountSnapshot, OrderView } from "../../types";
import { isoDate } from "../market/session";
import { toRupees } from "../money";
import { equityAt, sellable, type PriceSource } from "./ledger";
import { LIMITS, STARTING_CASH, type AccountState, type StoredOrder } from "./state";

const rupeesOrNull = (paise: number | null) => (paise === null ? null : toRupees(paise));

export function orderView(order: StoredOrder): OrderView {
  return {
    id: order.id,
    symbol: order.symbol,
    side: order.side,
    quantity: order.quantity,
    filled_quantity: order.filled,
    order_type: order.type,
    price: rupeesOrNull(order.price),
    trigger_price: rupeesOrNull(order.trigger),
    status: order.status,
    average_price: rupeesOrNull(order.averagePrice),
    charges: toRupees(order.charges),
    reason: order.reason,
    placed_at: order.placedAt,
  };
}

export function accountView(state: AccountState, prices: PriceSource): AccountSnapshot {
  const equity = equityAt(state, (symbol) => prices.last(symbol));
  const cost = state.holdings.reduce((sum, holding) => sum + holding.cost, 0);
  return {
    cash: toRupees(state.cash),
    equity: toRupees(equity),
    starting_cash: toRupees(STARTING_CASH),
    realised_pnl: toRupees(state.realised),
    unrealised_pnl: toRupees(equity - state.cash - cost),
    charges_paid: toRupees(state.charges),
    positions: state.holdings.map(({ symbol, quantity, cost }) => {
      const last = prices.last(symbol);
      return {
        symbol,
        quantity,
        average_price: toRupees(cost / quantity),
        last_price: toRupees(last),
        market_value: toRupees(last * quantity),
        unrealised_pnl: toRupees(last * quantity - cost),
        sellable_quantity: sellable(state, symbol, prices.session),
      };
    }),
    orders: state.orders.map(orderView),
    limits: { ...LIMITS },
    kill_switch: { ...state.kill },
    synthetic: true,
    as_of: isoDate(prices.session),
  };
}
