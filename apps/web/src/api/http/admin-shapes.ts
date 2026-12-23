import { ROLES, type LimitSet, type User } from "../types";
import { type Decode, list, money, number, object, oneOf, record, text } from "./decode";

export const user = object<User>({ name: text, role: oneOf(ROLES), created_at: text });
export const userList = object({ users: list(user) });

const known = object<LimitSet>({
  version: number,
  max_order_value: money,
  max_quantity: number,
  max_position_pct: number,
  max_sector_pct: number,
  max_gross_exposure_pct: number,
  max_open_positions: number,
  max_daily_loss: money,
  max_drawdown_pct: number,
  price_collar_pct: number,
  circuit_band_pct: number,
  tick_size: money,
  max_price_age_sessions: number,
  max_orders_per_second: number,
  max_auto_fills_per_strategy: number,
  instrument_rules: record as Decode<LimitSet["instrument_rules"]>,
});

/**
 * The limits of an account. The whole set goes back on a change, and the backend refuses one that is
 * incomplete, so a limit that this app doesn't know yet is kept.
 */
export const limitsOf: Decode<LimitSet> = (value, path) => {
  const { limits } = record(value, path);
  return { ...record(limits, "limits"), ...known(limits, "limits") };
};
