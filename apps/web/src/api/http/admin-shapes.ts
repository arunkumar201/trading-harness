import {
  ROLES,
  type LimitSet,
  type OwnAccount,
  type OwnSession,
  type Permission,
  type TwoStepRules,
  type TwoStepSetup,
  type User,
} from "../types";
import {
  type Decode,
  flag,
  list,
  money,
  nullable,
  number,
  object,
  oneOf,
  record,
  text,
} from "./decode";

/** A backend from before these fields leaves them out. */
const since = <T>(decode: Decode<T>, before: T): Decode<T> => {
  return (value, path) => (value === undefined ? before : decode(value, path));
};

export const user = object<User>({
  name: text,
  role: oneOf(ROLES),
  created_at: text,
  disabled: since(flag, false),
  must_change_password: since(flag, false),
  two_step: since(flag, false),
  last_login_at: nullable(text),
  sessions: since(number, 0),
  email: since(nullable(text), null),
});
export const userList = object({ users: list(user) });

export const ownAccount = object<OwnAccount>({
  kind: oneOf(["user", "owner", "local"] as const),
  name: nullable(text),
  role: nullable(oneOf(ROLES)),
  created_at: nullable(text),
  password_set_at: nullable(text),
  two_step: flag,
  two_step_required: flag,
  recovery_codes_left: number,
  email: since(nullable(text), null),
});
export const ownSessions = object({
  sessions: list(
    object<OwnSession>({
      id: text,
      created_at: text,
      last_seen_at: text,
      ends_at: text,
      client: nullable(text),
      agent: nullable(text),
      current: flag,
    }),
  ),
});
export const endedSessions = object({ ended: number });
export const twoStepSetup = object<TwoStepSetup>({ secret: text, uri: text });
const twoStepRule = oneOf(["nobody", "admins", "everyone"] as const);
export const twoStepRules = object<TwoStepRules>({ server: twoStepRule, company: twoStepRule });
export const recoveryCodes = object({ recovery_codes: list(text) });
export const permissionList = object({
  permissions: list(
    object<Permission>({
      key: text,
      area: text,
      label: text,
      roles: list(oneOf(ROLES)),
      recent_login: flag,
    }),
  ),
});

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
