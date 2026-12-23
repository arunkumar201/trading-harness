import type { LimitUse } from "@/api/types";
import { formatInr, formatPercent, formatQuantity } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { LIMIT_NAMES } from "@/lib/limit-names";

/** A limit that this version has no words for still shows, under the backend's own name. */
export function limitName({ name, subject }: LimitUse): string {
  const words = LIMIT_NAMES[name] ?? name.replaceAll("_", " ");
  if (subject === null) return words;
  return `${words}: ${name === "max_position_pct" ? labelOf(subject) : subject}`;
}

export function limitAmount(unit: LimitUse["unit"], value: string): string {
  if (unit === "inr") return formatInr(value);
  return unit === "percent"
    ? formatPercent(Number(value), { signed: false })
    : formatQuantity(Number(value));
}
