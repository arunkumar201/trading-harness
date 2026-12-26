import type { AccountSnapshot, OrderView } from "../../types";
import { isoDate } from "../market/session";
import { toMoney } from "../money";
import { equityAt, sellable, type PriceSource } from "./ledger";
import { LIMITS, STARTING_CASH, tradingOf, type AccountState, type StoredOrder } from "./state";

const moneyOrNull = (paise: number | null) => (paise === null ? null : toMoney(paise));

export function orderView(order: StoredOrder): OrderView {
  return {
    id: order.id,
    symbol: order.symbol,
    currency: "INR",
    side: order.side,
    quantity: order.quantity,
    filled_quantity: order.filled,
    order_type: order.type,
    price: moneyOrNull(order.price),
    trigger_price: moneyOrNull(order.trigger),
    status: order.status,
    average_price: moneyOrNull(order.averagePrice),
    charges: toMoney(order.charges),
    reason: order.reason,
    placed_at: order.placedAt,
    filled_at: order.filledAt ?? null,
  };
}

export function accountView(state: AccountState, prices: PriceSource): AccountSnapshot {
  const equity = equityAt(state, (symbol) => prices.last(symbol));
  const cost = state.holdings.reduce((sum, holding) => sum + holding.cost, 0);
  const rupees = {
    cash: toMoney(state.cash),
    equity: toMoney(equity),
    starting_cash: toMoney(STARTING_CASH),
    realised_pnl: toMoney(state.realised),
    unrealised_pnl: toMoney(equity - state.cash - cost),
    charges_paid: toMoney(state.charges),
  };
  return {
    ...rupees,
    balances: [{ currency: "INR", ...rupees }],
    total: null,
    positions: state.holdings.map(({ symbol, quantity, cost }) => {
      const last = prices.last(symbol);
      return {
        symbol,
        currency: "INR",
        quantity,
        average_price: toMoney(cost / quantity),
        last_price: toMoney(last),
        market_value: toMoney(last * quantity),
        unrealised_pnl: toMoney(last * quantity - cost),
        sellable_quantity: sellable(state, symbol, prices.session),
      };
    }),
    orders: state.orders.map(orderView),
    limits: {
      ...LIMITS,
      max_order_value: toMoney(LIMITS.max_order_value * 100),
      max_daily_loss: toMoney(LIMITS.max_daily_loss * 100),
      tick_size: toMoney(LIMITS.tick_size * 100),
    },
    ...tradingOf(state),
    kill_switch: { ...state.kill },
    synthetic: true,
    as_of: isoDate(prices.session),
  };
}
