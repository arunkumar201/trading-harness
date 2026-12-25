/**
 * The plans as `apps/api/src/harness_api/billing/plans.py` has them today. No price has been chosen there,
 * so none is shown here. Change both together.
 */
export const PLANS = [
  { name: "Trial", about: "To try everything with a small group.", note: "For 14 days" },
  {
    name: "Team",
    about: "For one desk that works with it every day.",
    note: "Billing period not set",
  },
  { name: "Business", about: "For several desks.", note: "Billing period not set" },
] as const;

/** What a plan limits, then its number for Trial, Team and Business. */
export const LIMITS: readonly (readonly [string, string, string, string])[] = [
  ["People with an account", "3", "10", "50"],
  ["Active alerts", "10", "100", "1,000"],
  ["Assistant messages a month", "100", "2,000", "15,000"],
  ["Research runs a month", "10", "100", "500"],
  ["Backtests a month", "20", "300", "2,000"],
  ["AI model budget a month", "US$5", "US$50", "US$300"],
];
