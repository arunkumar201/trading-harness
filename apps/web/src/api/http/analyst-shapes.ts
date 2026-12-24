import {
  RESEARCH_CONFIDENCES,
  RESEARCH_SIDES,
  RESEARCH_STATUSES,
  RESEARCH_STEP_STATES,
  type ResearchAnswer,
  type ResearchPlan,
  type ResearchReport,
  type ResearchRun,
  type ResearchStatus,
} from "../types";
import { type Decode, flag, list, nullable, object, oneOf, text, withDefault } from "./decode";

/** The `data` of tool results from packages/research. */

const status = oneOf(RESEARCH_STATUSES);

export const researchRuns = object<{ runs: ResearchRun[] }>({
  runs: list(object({ run_id: text, symbol: text, question: text, status, created_at: text })),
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
});

const progress = withDefault(list(object({ name: text, state: oneOf(RESEARCH_STEP_STATES) })), []);

export const researchAnswer: Decode<ResearchAnswer> = (value, path) => {
  const state = researchState(value, path);
  const steps = object<Pick<ResearchAnswer, "progress">>({ progress })(value, path);
  return { ...state, ...steps, report: state.status === "done" ? report(value, path) : null };
};
