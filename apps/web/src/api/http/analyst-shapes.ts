import {
  BALANCES,
  RESEARCH_DEPTHS,
  STEP_STATES,
  type AiUsage,
  type CitedText,
  type DebatePoint,
  type ResearchDebate,
  type ResearchEvent,
  type ResearchOptions,
  type ResearchStep,
  RESEARCH_CONFIDENCES,
  RESEARCH_SIDES,
  RESEARCH_STATUSES,
  type ResearchAnswer,
  type ResearchPlan,
  type ResearchReport,
  type ResearchRun,
  type ResearchStatus,
} from "../types";
import {
  type Decode,
  flag,
  list,
  nullable,
  number,
  object,
  oneOf,
  text,
  withDefault,
} from "./decode";

/** The `data` of tool results from packages/research. */

const status = oneOf(RESEARCH_STATUSES);

export const researchRuns = object<{ runs: ResearchRun[] }>({
  runs: list(
    object({
      run_id: text,
      symbol: text,
      question: text,
      depth: withDefault(oneOf(RESEARCH_DEPTHS), "standard"),
      status,
      created_at: text,
    }),
  ),
});

export const researchState = object<{ run_id: string; status: ResearchStatus }>({
  run_id: text,
  status,
});

export const researchPlan = object<ResearchPlan>({
  symbol: text,
  question: text,
  steps: list(object({ name: text, title: text, does: text, sources: list(text), optional: flag })),
  reviewer: text,
  gaps: list(text),
  cost: text,
});

const cited = { text, claims: list(number) };

const debate = object<ResearchDebate>({
  points: list(
    object<DebatePoint>({
      ...cited,
      id: text,
      side: oneOf(["for", "against"] as const),
      answers: nullable(text),
    }),
  ),
  risks: list(object<CitedText>(cited)),
  unsettled: list(object<CitedText>(cited)),
  invalidation: list(object<CitedText>(cited)),
  balance: nullable(oneOf(BALANCES)),
});

const report = object<ResearchReport>({
  symbol: text,
  question: text,
  created_at: text,
  model: text,
  claims: list(
    object({
      text,
      sources: list(text),
      agent: text,
      opinion: flag,
      note: nullable(text),
      side: withDefault(oneOf(RESEARCH_SIDES), "neutral"),
      confidence: withDefault(oneOf(RESEARCH_CONFIDENCES), "low"),
    }),
  ),
  sources: list(
    object({
      id: text,
      title: text,
      quote: withDefault(text, ""),
      url: nullable(text),
      as_of: nullable(text),
      available_at: nullable(text),
      provider: text,
      synthetic: flag,
    }),
  ),
  removed: withDefault(list(text), []),
  warnings: withDefault(list(text), []),
  points_to_weigh: withDefault(list(text), []),
  synthetic: flag,
  debate: withDefault(nullable(debate), null),
});

export const researchAnswer: Decode<ResearchAnswer> = (value, path) => {
  const state = researchState(value, path);
  return { ...state, report: state.status === "done" ? report(value, path) : null };
};

export const researchOptions = object<ResearchOptions>({
  model: nullable(text),
  depths: list(
    object({
      depth: oneOf(RESEARCH_DEPTHS),
      open: flag,
      reason: nullable(text),
      max_cost_usd: number,
      rounds: number,
      runs_per_day: number,
    }),
  ),
});

const runEvent = object({ status, steps: list(text) });
const stepEvent = object<ResearchStep>({
  id: number,
  step: text,
  state: oneOf(STEP_STATES),
  detail: text,
  at: text,
});

/** Null for a kind of event that this app doesn't know. */
export const researchEvent = (event: string, value: unknown): ResearchEvent | null => {
  if (event === "run") return { type: "run", ...runEvent(value, event) };
  return event === "step" ? { type: "step", step: stepEvent(value, event) } : null;
};

const feature = oneOf(["chat", "research", "committee"] as const);

export const aiUsage = object<AiUsage>({
  model: nullable(text),
  input_usd_per_million: number,
  output_usd_per_million: number,
  days: number,
  features: list(
    object({
      feature,
      integration: text,
      title: text,
      state: text,
      month_usd: number,
      monthly_cap_usd: number,
      daily_cap_usd_per_person: number,
    }),
  ),
  rows: list(
    object({
      day: text,
      owner: text,
      name: text,
      feature,
      calls: number,
      failed: number,
      input_tokens: number,
      output_tokens: number,
      cost_usd: number,
    }),
  ),
  budget_used_usd: number,
  budget_usd: nullable(number),
});
