const REASONS: Record<string, string> = {
  low_liquidity: "traded too little",
  return_too_small_after_costs: "return too small after costs",
  direction_unclear: "direction unclear",
  loss_risk_too_high: "chance of a loss too high",
  missing_numbers: "a number is missing",
};

const reasonText = (reason: string): string => REASONS[reason] ?? reason.replaceAll("_", " ");

/** 30 return too small after costs, 4 direction unclear */
export const leftOutText = (leftOut: Record<string, number>): string =>
  Object.entries(leftOut)
    .sort(([, a], [, b]) => b - a)
    .map(([reason, count]) => `${count} ${reasonText(reason)}`)
    .join(", ");
