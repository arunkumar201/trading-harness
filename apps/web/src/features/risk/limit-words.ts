import type { LimitUse } from "@/api/types";
import { formatInr, formatPercent, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";

const NAMES: Record<string, string> = {
  max_daily_loss: "Loss this session",
  max_drawdown_pct: "Fall from the highest equity",
  max_position_pct: "Largest stock",
  max_sector_pct: "Largest sector",
  max_gross_exposure_pct: "All holdings and waiting buys",
  max_open_positions: "Stocks held or being bought",
  max_auto_fills_per_strategy: "Automatic fills of one strategy",
  max_order_value: "Value of one order",
  max_quantity: "Shares in one order",
  price_collar_pct: "Limit price away from its reference",
  circuit_band_pct: "Price away from the last close",
  tick_size: "Smallest price step",
  max_orders_per_second: "New orders in one second",
  max_price_age_sessions: "Sessions that prices may be behind",
};

/** A limit that this version has no words for still shows, under the backend's own name. */
export function limitName({ name, subject }: LimitUse): string {
  const words = NAMES[name] ?? name.replaceAll("_", " ");
  if (subject === null) return words;
  return `${words}: ${name === "max_position_pct" ? labelOf(subject) : subject}`;
}

export function limitAmount(unit: LimitUse["unit"], value: string): string {
  if (unit === "inr") return formatInr(value);
  return unit === "percent"
    ? formatPercent(Number(value), { signed: false })
    : formatQuantity(Number(value));
}
