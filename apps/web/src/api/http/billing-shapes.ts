import type { Billing, Meter, Plan } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

const plan = object<Plan>({
  key: oneOf(["unlimited", "trial", "team", "business"] as const),
  name: text,
  about: text,
  limits: object<Record<Meter, number | null>>({
    seats: nullable(number),
    alerts: nullable(number),
    assistant_messages: nullable(number),
    research_runs: nullable(number),
    backtests: nullable(number),
    ai_cost: nullable(number),
  }),
  price: nullable(text),
  trial_days: nullable(number),
});

export const billing = object<Billing>({
  plan,
  status: oneOf(["active", "trial", "trial_ended"] as const),
  trial_ends_at: nullable(text),
  resets_on: text,
  usage: list(
    object<Billing["usage"][number]>({
      meter: oneOf([
        "seats",
        "alerts",
        "assistant_messages",
        "research_runs",
        "backtests",
        "ai_cost",
      ] as const),
      used: nullable(number),
      limit: nullable(number),
      own_limit: flag,
      monthly: flag,
    }),
  ),
  plans: list(plan),
  provider: nullable(
    object<NonNullable<Billing["provider"]>>({
      name: text,
      sample: flag,
    }),
  ),
});
