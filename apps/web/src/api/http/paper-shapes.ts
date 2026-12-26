import {
  type DraftList,
  type AccountBalance,
  type AccountSnapshot,
  type AuditPage,
  type ExchangeRate,
  type Metric,
  ORDER_TYPES,
  type OrderPage,
  type OrderView,
  type PaperPerformance,
  type RiskData,
} from "../types";
import { flag, list, money, nullable, number, object, oneOf, text, withDefault } from "./decode";
import { orderDraft } from "../order-draft";
import { stockKey } from "./market-shapes";

const fillsIn = oneOf(["CLOSE", "DAY", "PRACTICE"]);

export const orderView = object<OrderView>({
  id: text,
  symbol: stockKey,
  currency: withDefault(text, "INR"),
  side: oneOf(["BUY", "SELL"]),
  quantity: number,
  filled_quantity: number,
  order_type: oneOf(ORDER_TYPES),
  price: nullable(money),
  trigger_price: nullable(money),
  status: oneOf(["OPEN", "PARTIAL", "COMPLETE", "CANCELLED", "REJECTED"]),
  average_price: nullable(money),
  charges: money,
  reason: nullable(text),
  placed_at: text,
  filled_at: nullable(text),
  fills_in: withDefault(nullable(fillsIn), null),
  fills_on: withDefault(nullable(text), null),
  synthetic: withDefault(nullable(flag), null),
  state: nullable(
    oneOf([
      "INITIALIZED",
      "DENIED",
      "SUBMITTED",
      "ACCEPTED",
      "PARTIALLY_FILLED",
      "FILLED",
      "CANCEL_PENDING",
      "CANCELED",
      "REJECTED",
      "EXPIRED",
      "UNKNOWN",
    ]),
  ),
});

export const draftList = object<DraftList>({ drafts: list(orderDraft), synthetic: flag });

export const orderPage = object<OrderPage>({
  orders: list(orderView),
  next_cursor: nullable(text),
});

const balance = object<AccountBalance>({
  currency: text,
  cash: money,
  equity: money,
  starting_cash: money,
  realised_pnl: money,
  unrealised_pnl: money,
  charges_paid: money,
});

const total = object<NonNullable<AccountSnapshot["total"]>>({
  currency: text,
  equity: money,
  cash: money,
  holdings: money,
  rates: list(
    object<ExchangeRate>({
      currency: text,
      rate: money,
      as_of: nullable(text),
      source: nullable(text),
      synthetic: nullable(flag),
    }),
  ),
});

export const accountSnapshot = object<AccountSnapshot>({
  cash: money,
  equity: money,
  starting_cash: money,
  realised_pnl: money,
  unrealised_pnl: money,
  charges_paid: money,
  balances: withDefault(list(balance), []),
  total: withDefault(nullable(total), null),
  positions: list(
    object({
      symbol: stockKey,
      currency: withDefault(text, "INR"),
      quantity: number,
      average_price: money,
      last_price: money,
      market_value: money,
      unrealised_pnl: money,
      sellable_quantity: number,
    }),
  ),
  orders: list(orderView),
  limits: object({
    max_order_value: money,
    max_position_pct: number,
    max_open_positions: number,
    max_daily_loss: money,
    tick_size: withDefault(money, "0.01"),
  }),
  trading_state: oneOf(["ACTIVE", "REDUCING", "HALTED"]),
  trading_state_reason: nullable(text),
  kill_switch: object({ engaged: flag, reason: nullable(text) }),
  fills_in: withDefault(fillsIn, "CLOSE"),
  reset_at: withDefault(nullable(text), null),
  synthetic: flag,
  as_of: text,
});

export const riskData = object<RiskData>({
  limits_version: number,
  limits: list(
    object({
      name: text,
      unit: oneOf(["inr", "percent", "count"]),
      limit: money,
      used: nullable(money),
      used_pct: nullable(number),
      subject: nullable(text),
    }),
  ),
  exceptions: list(stockKey),
  trading_state: oneOf(["ACTIVE", "REDUCING", "HALTED"]),
  trading_state_reason: nullable(text),
  synthetic: flag,
  as_of: text,
});

const metric = object<Metric>({ value: nullable(number), reason: nullable(text) });

export const paperPerformance = object<PaperPerformance>({
  since: text,
  as_of: text,
  sessions: number,
  points: list(object({ date: text, equity: money, benchmark: nullable(number) })),
  total_return: metric,
  max_drawdown: metric,
  volatility: metric,
  sharpe: metric,
  benchmark: object({ name: text, note: text, total_return: metric }),
  excess_return: metric,
  source: text,
  synthetic: flag,
});

export const auditPage = object<AuditPage>({
  entries: list(
    object({
      seq: number,
      at: text,
      actor: text,
      action: text,
      reason: nullable(text),
      limits_version: nullable(number),
      trace_id: nullable(text),
      orders: list(
        object({
          id: nullable(text),
          symbol: stockKey,
          side: oneOf(["BUY", "SELL"]),
          quantity: number,
        }),
      ),
      user: withDefault(nullable(text), null),
      user_change: withDefault(
        nullable(
          object({
            role_before: nullable(text),
            role_after: nullable(text),
            done: list(
              oneOf(["turned_off", "turned_on", "new_password", "temporary_password", "new_email"]),
            ),
          }),
        ),
        null,
      ),
      integration: withDefault(nullable(text), null),
    }),
  ),
  next: nullable(number),
});
