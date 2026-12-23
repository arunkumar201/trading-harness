import type { LimitUse, RiskData } from "../../types";
import { isoDate } from "../market/session";
import { toMoney } from "../money";
import { committedTo, equityAt, type PriceSource } from "./ledger";
import { LIMITS, type AccountState } from "./state";

/** Rounded down, as the API does, so a limit never looks reached before it is. */
const roundDown = (value: number, digits: number): number =>
  Math.floor(value * 10 ** digits + 1e-9) / 10 ** digits;

const used = (
  use: Pick<LimitUse, "name" | "unit" | "limit" | "used">,
  share: number,
  subject: string | null = null,
): LimitUse => ({ ...use, used_pct: roundDown(share * 100, 1), subject });

/** The limits this sample checks, and how much of each is used. The real backend has more. */
export function riskView(state: AccountState, prices: PriceSource): RiskData {
  const last = (symbol: string) => prices.last(symbol);
  const equity = equityAt(state, last);
  const committed = committedTo(state, last);
  const loss = Math.max(0, state.dayStart.equity - equity);
  const [stock, value] = [...committed].reduce<[string | null, number]>(
    (top, item) => (item[1] > top[1] ? item : top),
    [null, 0],
  );
  const share = equity > 0 ? (value / equity) * 100 : 0;
  return {
    limits_version: 1,
    limits: [
      used(
        {
          name: "max_daily_loss",
          unit: "inr",
          limit: toMoney(LIMITS.max_daily_loss * 100),
          used: toMoney(loss),
        },
        loss / (LIMITS.max_daily_loss * 100),
      ),
      used(
        {
          name: "max_position_pct",
          unit: "percent",
          limit: String(LIMITS.max_position_pct),
          used: roundDown(share, 2).toFixed(2),
        },
        share / LIMITS.max_position_pct,
        stock,
      ),
      used(
        {
          name: "max_open_positions",
          unit: "count",
          limit: String(LIMITS.max_open_positions),
          used: String(committed.size),
        },
        committed.size / LIMITS.max_open_positions,
      ),
      {
        name: "max_order_value",
        unit: "inr",
        limit: toMoney(LIMITS.max_order_value * 100),
        used: null,
        used_pct: null,
        subject: null,
      },
    ],
    exceptions: [],
    trading_state: state.kill.engaged ? "HALTED" : "ACTIVE",
    trading_state_reason: state.kill.reason,
    synthetic: true,
    as_of: isoDate(prices.session),
  };
}
