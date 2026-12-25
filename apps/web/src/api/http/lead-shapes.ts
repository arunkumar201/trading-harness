import type {
  Idea,
  IdeaBriefs,
  IdeaPoint,
  Lead,
  LeadEvenings,
  LeadRecord,
  LeadRecordRow,
  LeadResult,
  LeadRuleReport,
  LeadRuleResult,
  LeadRuleTest,
  LeadMessages,
  LeadTotal,
  Leads,
} from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

export const leads = object<Leads>({
  day: nullable(text),
  synthetic: flag,
  recorded_at: nullable(text),
  unlisted_day: nullable(text),
  issues: list(text),
  leads: list(
    object<Lead>({
      instrument_id: text,
      symbol: text,
      name: text,
      rank: number,
      rules: list(text),
      reasons: list(text),
      against: list(text),
      close: text,
      invalid_below: text,
      sources: list(object({ title: text, url: nullable(text) })),
    }),
  ),
});

const result = object<LeadResult>({
  horizon: number,
  status: oneOf(["open", "done", "no_result"] as const),
  ended_on: nullable(text),
  return_pct: nullable(number),
  average_pct: nullable(number),
});

export const leadRecord = object<LeadRecord>({
  synthetic: flag,
  needed: number,
  count: number,
  evenings: object<LeadEvenings>({ saved: number, expected: number, missing: list(text) }),
  totals: list(
    object<LeadTotal>({
      horizon: number,
      finished: number,
      open: number,
      without_result: number,
      beat_average: number,
      mean_return_pct: nullable(number),
      mean_average_pct: nullable(number),
      enough: flag,
    }),
  ),
  rows: list(
    object<LeadRecordRow>({
      day: text,
      instrument_id: text,
      symbol: text,
      name: text,
      rank: number,
      rules: list(text),
      close: text,
      invalid_below: text,
      broken: nullable(flag),
      results: list(result),
    }),
  ),
});

export const leadRuleTest = object<LeadRuleTest>({
  id: text,
  rule: oneOf(["breakout", "announcement"] as const),
  state: oneOf(["queued", "running", "done", "failed"] as const),
  error: nullable(text),
  report: nullable(
    object<LeadRuleReport>({
      synthetic: flag,
      first: text,
      last: text,
      days: number,
      quiet_days: number,
      stocks: number,
      charges: text,
      needed: number,
      cautions: list(text),
      results: list(
        object<LeadRuleResult>({
          horizon: number,
          leads: number,
          lead_days: number,
          open: number,
          without_result: number,
          beat_average_pct: nullable(number),
          mean_return_pct: nullable(number),
          mean_average_pct: nullable(number),
          difference_pct: nullable(number),
          error_pct: nullable(number),
        }),
      ),
    }),
  ),
});

export const leadMessages = object<LeadMessages>({
  on: flag,
  when_empty: flag,
  available: flag,
  email: nullable(text),
  last: nullable(object({ day: text, sent: flag })),
});

const points = list(
  object<IdeaPoint>({
    text,
    opinion: flag,
    synthetic: flag,
    sources: list(object({ title: text, url: nullable(text) })),
  }),
);

export const ideaBriefs = object<IdeaBriefs>({
  synthetic: flag,
  stocks: number,
  waiting_day: nullable(text),
  brief: nullable(
    object<NonNullable<IdeaBriefs["brief"]>>({
      day: text,
      synthetic: flag,
      made_at: text,
      analysed: flag,
      ideas: list(
        object<Idea>({
          rank: number,
          lead_rank: number,
          instrument_id: text,
          symbol: text,
          name: text,
          close: text,
          invalid_below: text,
          reasons: list(text),
          against: list(text),
          why_not: nullable(text),
          proven_for: number,
          proven_against: number,
          speaks_for: points,
          speaks_against: points,
          facts: points,
          unknown: list(text),
          notes: list(text),
          synthetic: flag,
        }),
      ),
    }),
  ),
});
