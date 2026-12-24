import { macd, rsi, sma } from "@/lib/indicators";
import { labelOf, toInstrumentId, toKey } from "@/lib/instrument";

import { ApiError } from "../../client";
import type {
  LiveAnalysis,
  Scan,
  ScanQuery,
  ScanRow,
  Signal,
  Technicals,
  Trend,
} from "../../http/analysis-shapes";
import type { ToolResult } from "../../types";
import type { SampleMarket } from "../market/market";
import { isoDate } from "../market/session";
import { at, toRupees } from "../money";

/**
 * The technical reading of packages/analysis, worked out on the simulated prices. The rules and the
 * points are those of `harness_analysis/score.py`. Volume is never judged here, so the other 85
 * points are scaled to 100, as the service does when it can't judge it.
 */

const SOURCE = "Sample prices";
/** Enough for the longest average, and for the exponential ones to forget where they began. */
const SESSIONS = 200;

const TREND_POINTS: Record<Trend, number> = {
  strong_up: 30,
  up: 26,
  weak_up: 18,
  sideways: 12,
  weak_down: 8,
  down: 4,
  strong_down: 0,
};

/** How far MA5 is from MA20, in percent of the lower one. */
interface Averages {
  ma5: number;
  ma10: number;
  ma20: number;
}

const spread = ({ ma5, ma20 }: Averages) => (Math.abs(ma5 - ma20) / Math.min(ma5, ma20)) * 100;

function trendOf(now: Averages, earlier: Averages): Trend {
  const { ma5, ma10, ma20 } = now;
  const widens = spread(now) > 5;
  if (ma5 > ma10 && ma10 > ma20) {
    return widens && (earlier.ma5 < earlier.ma20 || spread(now) > spread(earlier))
      ? "strong_up"
      : "up";
  }
  if (ma5 > ma10) return "weak_up";
  if (ma5 < ma10 && ma10 < ma20) {
    return widens && (earlier.ma5 > earlier.ma20 || spread(now) > spread(earlier))
      ? "strong_down"
      : "down";
  }
  return ma5 < ma10 ? "weak_down" : "sideways";
}

function signalOf(score: number, trend: Trend): Signal {
  const isUp = trend === "strong_up" || trend === "up";
  if (score >= 80 && isUp) return "strong_buy";
  if (score >= 60 && (isUp || trend === "weak_up")) return "buy";
  if (score >= 40 && (score < 60 || trend === "sideways" || trend === "weak_down")) return "wait";
  return score < 20 || trend === "down" || trend === "strong_down" ? "strong_sell" : "sell";
}

const signed = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(1)}%`;

function biasPart(bias: number, trend: Trend): { points: number; reason?: string; risk?: string } {
  const under = Math.abs(bias).toFixed(1);
  if (bias <= -5) {
    return { points: 8, risk: `Price is ${under}% under MA5 and may be breaking down.` };
  }
  if (bias <= -3) {
    return { points: 16, reason: `Price is ${under}% under MA5. Watch whether it holds.` };
  }
  if (bias < 0) return { points: 20, reason: `Price is ${under}% under MA5, a small pullback.` };
  if (bias < 2) return { points: 18, reason: `Price is close to MA5 (${signed(bias)}).` };
  if (bias < 5) return { points: 14, reason: `Price is a little above MA5 (${signed(bias)}).` };
  if (trend === "strong_up" && bias <= 7.5) {
    return { points: 10, reason: `Price is ${under}% above MA5 in a strong trend.` };
  }
  return { points: 4, risk: `Price is ${under}% above MA5. That is stretched.` };
}

const round = (value: number, digits = 2) => Number(value.toFixed(digits));

function read(closes: readonly number[], high20: number): Technicals {
  const last = closes.length - 1;
  const [ma5s, ma10s, ma20s, ma60s] = [5, 10, 20, 60].map((period) => sma(closes, period));
  const averages = (i: number): Averages => ({
    ma5: ma5s?.[i] ?? 0,
    ma10: ma10s?.[i] ?? 0,
    ma20: ma20s?.[i] ?? 0,
  });
  const price = at(closes, last);
  const { ma5, ma10, ma20 } = averages(last);
  const trend = trendOf({ ma5, ma10, ma20 }, averages(last - 4));
  const reasons: string[] = [];
  const risks: string[] = [];
  let score = TREND_POINTS[trend];
  if (trend === "up" || trend === "strong_up") {
    reasons.push("Averages are stacked upward (MA5 above MA10 above MA20).");
  } else if (trend === "down" || trend === "strong_down") {
    risks.push("Averages are stacked downward.");
  }

  const bias = (price / ma5 - 1) * 100;
  const near = biasPart(bias, trend);
  score += near.points;
  if (near.reason) reasons.push(near.reason);
  if (near.risk) risks.push(near.risk);

  const support: number[] = [];
  for (const [name, level] of [
    ["MA5", ma5],
    ["MA10", ma10],
  ] as const) {
    if (level > price || price > level * 1.02) continue;
    score += 5;
    support.push(level);
    reasons.push(`Price is holding just above ${name}.`);
  }
  if (price >= ma20) support.push(ma20);

  const lines = macd(closes);
  const [dif = 0, dea = 0, wasDif = 0, wasDea = 0] = [
    lines.macd[last],
    lines.signal[last],
    lines.macd[last - 1],
    lines.signal[last - 1],
  ].map((value) => value ?? 0);
  const turnedUp = (wasDif <= wasDea && dif > dea) || (wasDif <= 0 && dif > 0);
  const turnedDown = !turnedUp && ((wasDif >= wasDea && dif < dea) || (wasDif >= 0 && dif < 0));
  const isBearish = dif < 0 && dea < 0;
  if (turnedUp) {
    score += dif > 0 ? 15 : 12;
    reasons.push("MACD has just turned up.");
  } else if (turnedDown) risks.push("MACD has just turned down.");
  else score += isBearish ? 2 : 8;

  const strength = rsi(closes, 12)[last] ?? 50;
  if (strength > 70) risks.push(`RSI is ${strength.toFixed(0)}, which is overbought.`);
  else if (strength > 60) score += 8;
  else if (strength >= 40) score += 5;
  else if (strength >= 30) score += 3;
  else {
    score += 10;
    reasons.push(`RSI is ${strength.toFixed(0)}, which is oversold.`);
  }

  score = Math.min(100, Math.round((score * 100) / 85));
  return {
    score,
    signal: signalOf(score, trend),
    trend,
    ma5: round(ma5),
    ma10: round(ma10),
    ma20: round(ma20),
    ma60: round(ma60s?.[last] ?? ma20),
    macd: { dif: round(dif, 4), dea: round(dea, 4) },
    rsi: { rsi12: round(strength) },
    support: support.map((level) => round(level)),
    resistance: high20 > price ? [round(high20)] : [],
    checklist: [
      { check: "Trend is up", passed: trend === "up" || trend === "strong_up" },
      { check: "Not stretched above MA5", passed: bias < 5 },
      { check: "MACD is not turning down", passed: turnedUp || !(turnedDown || isBearish) },
      { check: "RSI is not overbought", passed: strength <= 70 },
      { check: "Volume shows no selling pressure", passed: null },
      { check: "Price is above VWAP", passed: null },
    ],
    reasons,
    risks,
  };
}

export class SampleAnalysis {
  private readonly market: SampleMarket;

  constructor(market: SampleMarket) {
    this.market = market;
  }

  one({ symbol }: { symbol: string }): ToolResult {
    const analysis = this.analyse(this.known(symbol));
    const { score = 0, trend = "" } = analysis.technicals ?? {};
    return this.result(
      `${labelOf(symbol)}: score ${score}/100, trend ${trend.replace("_", " ")}. This is a technical reading of past prices, not a forecast or advice.`,
      { analysis },
      analysis.price_time,
    );
  }

  /** One page of every reading, filtered and sorted as `harness_analysis/scan.py` does it. */
  scan({ trend, pattern, sector, text, sort, descending, offset, limit }: ScanQuery): Scan {
    const rows = this.market.instruments.flatMap(({ symbol, name, sector }): ScanRow[] => {
      const { instrument, price, technicals } = this.analyse(symbol);
      if (!technicals) return [];
      const { prev_close } = this.market.quote(symbol);
      const { score, signal, trend, rsi } = technicals;
      return [
        {
          instrument,
          name,
          sector,
          price,
          change_pct: round((price / prev_close - 1) * 100),
          score,
          signal,
          trend,
          rsi: rsi.rsi12,
          volume_ratio: null,
          pattern: null,
          pattern_direction: null,
        },
      ];
    });
    const words = text.trim().toLowerCase();
    const fits = rows
      .filter(
        (row) =>
          (trend === null || row.trend === trend) &&
          (pattern === null || row.pattern_direction === pattern) &&
          (sector === null || row.sector === sector) &&
          `${row.instrument} ${row.name}`.toLowerCase().includes(words),
      )
      .sort((a, b) => a.instrument.localeCompare(b.instrument));
    const way = descending ? -1 : 1;
    if (sort === "symbol") {
      if (descending) fits.reverse();
    } else fits.sort((a, b) => way * ((a[sort] ?? 0) - (b[sort] ?? 0)));
    return {
      rows: fits.slice(offset, offset + limit),
      total: fits.length,
      read: rows.length,
      stocks: rows.length,
      loading: false,
      sectors: [...new Set(rows.map(({ sector }) => sector))].sort(),
      session: isoDate(this.market.session),
      price_time: null,
      live: true,
      synthetic: true,
      source: SOURCE,
      score_version: "1",
      score_tested: false,
    };
  }

  /** The sample keeps no record of past readings, so it has no changes to tell of. */
  events({ symbol }: { symbol?: string }): ToolResult {
    if (symbol) this.known(symbol);
    return this.result("Nothing has changed in the live analysis yet.", { events: [] }, null);
  }

  private known(symbol: string): string {
    const key = toKey(symbol);
    if (this.market.has(key)) return key;
    throw new ApiError("tool_error", `There is no stock named ${symbol}.`, 400);
  }

  private analyse(key: string): LiveAnalysis {
    const { close, high } = this.market.daily(key);
    const quote = this.market.quote(key);
    const closes = Array.from(close.slice(1 - SESSIONS), toRupees).concat(quote.last);
    const highs = Array.from(high.slice(-19), toRupees).concat(quote.high);
    return {
      instrument: toInstrumentId(key),
      status: "live",
      session: isoDate(this.market.session),
      price_time: new Date(quote.time).toISOString(),
      price: quote.last,
      volume: { ratio: null, basis: "unavailable" },
      intraday: { vwap: null },
      technicals: read(closes, Math.max(...highs)),
      patterns: [],
      synthetic: true,
      notes: ["Made-up demo data."],
    };
  }

  private result(summary: string, data: object, as_of: string | null): ToolResult {
    return { summary, data: { ...data }, source: SOURCE, as_of, synthetic: true };
  }
}
