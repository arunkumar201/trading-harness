/** Made-up leads over the sample market, so the screens work with no API. Always marked as sample. */
import { ApiError } from "../client";
import type { IdeaBriefs, LeadRecord, LeadResult, LeadRuleTest, Leads } from "../types";
import type { SampleMarket } from "./market/market";
import { isoDate } from "./market/session";
import { at, toMoney, toRupees } from "./money";

const PICKS = 3;
const HORIZONS = [5, 20] as const;

const picked = (market: SampleMarket) => market.instruments.slice(0, PICKS);

export function sampleLeads(market: SampleMarket): Leads {
  const day = at(market.days, market.days.length - 1);
  return {
    day: isoDate(day),
    synthetic: true,
    recorded_at: null,
    unlisted_day: null,
    issues: [],
    leads: picked(market).map(({ symbol, name, exchange }, i) => {
      const close = market.closeOn(symbol, day);
      return {
        instrument_id: `${exchange}:${symbol}`,
        symbol,
        name,
        rank: i + 1,
        rules: ["breakout"],
        reasons: [
          "Closed over its highest price of the 20 days before.",
          "Traded 2.4 times its usual volume.",
        ],
        against: ["It has already risen for several days."],
        close: toMoney(close),
        invalid_below: toMoney(close * 0.94),
        sources: [{ title: "Sample daily prices", url: null }],
      };
    }),
  };
}

const point = (words: string) => ({
  text: words,
  opinion: false,
  synthetic: true,
  sources: [{ title: "Sample daily prices", url: null }],
});

export function sampleIdeas(market: SampleMarket): IdeaBriefs {
  const { day, leads } = sampleLeads(market);
  return {
    synthetic: true,
    stocks: PICKS,
    waiting_day: null,
    brief: day
      ? {
          day,
          synthetic: true,
          made_at: `${day}T13:30:00Z`,
          analysed: false,
          ideas: leads.map((lead) => ({
            rank: lead.rank,
            lead_rank: lead.rank,
            instrument_id: lead.instrument_id,
            symbol: lead.symbol,
            name: lead.name,
            close: lead.close,
            invalid_below: lead.invalid_below,
            reasons: lead.reasons,
            against: lead.against,
            why_not: null,
            proven_for: 1,
            proven_against: 1,
            speaks_for: [point("It did better than most of its sector over the last month.")],
            speaks_against: [point("Its largest fall of the last year was 18%.")],
            facts: [],
            unknown: ["Results, debt and valuation are not in these sources."],
            notes: ["No AI model is connected, so this lists what was found without analysing it."],
            synthetic: true,
          })),
        }
      : null,
  };
}

const mean = (values: number[]) =>
  values.length
    ? Math.round((values.reduce((a, b) => a + b, 0) / values.length) * 100) / 100
    : null;

export function sampleLeadRecord(market: SampleMarket): LeadRecord {
  const { days } = market;
  // One lead day 25 sessions back has both results; one 8 sessions back has only the first.
  const rows = [8, 25].flatMap((back) => {
    const index = days.length - 1 - back;
    const day = at(days, index);
    return picked(market).map(({ symbol, name, exchange }, i) => {
      const close = market.closeOn(symbol, day);
      const results: LeadResult[] = HORIZONS.map((horizon) => {
        const end = index + horizon;
        if (end >= days.length) {
          return { horizon, status: "open", ended_on: null, return_pct: null, average_pct: null };
        }
        const change = toRupees(market.closeOn(symbol, at(days, end)) / close) * 10_000 - 100;
        return {
          horizon,
          status: "done",
          ended_on: isoDate(at(days, end)),
          return_pct: Math.round(change * 100) / 100,
          average_pct: 0.4,
        };
      });
      return {
        day: isoDate(day),
        instrument_id: `${exchange}:${symbol}`,
        symbol,
        name,
        rank: i + 1,
        rules: ["breakout"],
        close: toMoney(close),
        invalid_below: toMoney(close * 0.94),
        broken: false,
        results,
      };
    });
  });
  const totals = HORIZONS.map((horizon) => {
    const all = rows.flatMap((row) => row.results.filter((r) => r.horizon === horizon));
    const done = all.filter((r) => r.status === "done");
    return {
      horizon,
      finished: done.length,
      open: all.length - done.length,
      without_result: 0,
      beat_average: done.filter((r) => (r.return_pct ?? 0) > (r.average_pct ?? 0)).length,
      mean_return_pct: mean(done.map((r) => r.return_pct ?? 0)),
      mean_average_pct: mean(done.map((r) => r.average_pct ?? 0)),
      enough: false,
    };
  });
  const saved = new Set(rows.map((row) => row.day)).size;
  const evenings = { saved, expected: saved, missing: [] };
  return { synthetic: true, needed: 100, count: rows.length, totals, rows, evenings };
}

/** Invented figures, not a test of anything. The id of a test is its rule. */
export function sampleRuleTest({ days, instruments }: SampleMarket, rule: string): LeadRuleTest {
  if (rule !== "breakout" && rule !== "announcement") {
    throw new ApiError("not_found", "There is no test with that id.", 404);
  }
  const results = [
    { horizon: 5, mean_return_pct: -0.51, difference_pct: -0.12, error_pct: 0.39 },
    { horizon: 20, mean_return_pct: -0.35, difference_pct: -0.17, error_pct: 0.73 },
  ].map((result) => ({
    ...result,
    leads: 73,
    lead_days: 65,
    open: 1,
    without_result: 0,
    beat_average_pct: 51,
    mean_average_pct: Math.round((result.mean_return_pct - result.difference_pct) * 100) / 100,
  }));
  return {
    id: rule,
    rule,
    state: "done",
    error: null,
    report: {
      synthetic: true,
      first: isoDate(at(days, 0)),
      last: isoDate(at(days, days.length - 1)),
      days: days.length,
      quiet_days: days.length - 66,
      stocks: instruments.length,
      charges: "Sample delivery charges of about 0.24% for both ways.",
      needed: 100,
      results,
      cautions: ["These companies, prices and results are made up."],
    },
  };
}
