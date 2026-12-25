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

/**
 * The `data` of tool results from packages/analysis. The types are here too, because only the AI
 * view and the scan read them.
 */

export const TRENDS = [
  "strong_up",
  "up",
  "weak_up",
  "sideways",
  "weak_down",
  "down",
  "strong_down",
] as const;
export type Trend = (typeof TRENDS)[number];

export const SIGNALS = ["strong_buy", "buy", "wait", "sell", "strong_sell"] as const;
export type Signal = (typeof SIGNALS)[number];

export interface Technicals {
  /** 0 to 100. It describes past prices and forecasts nothing. */
  score: number;
  signal: Signal;
  trend: Trend;
  ma5: number;
  ma10: number;
  ma20: number;
  ma60: number;
  macd: { dif: number; dea: number };
  rsi: { rsi12: number };
  support: number[];
  resistance: number[];
  /** `passed` is null when it can't be judged. */
  checklist: { check: string; passed: boolean | null }[];
  reasons: string[];
  risks: string[];
}

export interface LiveAnalysis {
  instrument: string;
  /** "closed": the figures are for a finished session. */
  status: "live" | "stale" | "closed";
  session: string;
  price_time: string | null;
  price: number;
  volume: { ratio: number | null; basis: "same_time_of_day" | "full_day" | "unavailable" };
  intraday: { vwap: number | null };
  /** Null with too little history. `notes` then says how much it takes. */
  technicals: Technicals | null;
  patterns: { name: string; direction: string; date: string }[];
  synthetic: boolean;
  notes: string[];
}

export interface AnalysisEvent {
  seq: number;
  time: string;
  kind: string;
  message: string;
}

const technicals = object<Technicals>({
  score: number,
  signal: oneOf(SIGNALS),
  trend: oneOf(TRENDS),
  ma5: number,
  ma10: number,
  ma20: number,
  ma60: number,
  macd: object({ dif: number, dea: number }),
  rsi: object({ rsi12: number }),
  support: list(number),
  resistance: list(number),
  checklist: list(object({ check: text, passed: nullable(flag) })),
  reasons: list(text),
  risks: list(text),
});

export const liveAnalysis: Decode<{ analysis: LiveAnalysis }> = object({
  analysis: object<LiveAnalysis>({
    instrument: text,
    // A state this version doesn't know must not pass for live.
    status: oneOf(["live", "stale", "closed"], "stale"),
    session: text,
    price_time: nullable(text),
    price: number,
    volume: object({
      ratio: nullable(number),
      basis: oneOf(["same_time_of_day", "full_day", "unavailable"], "unavailable"),
    }),
    intraday: object({ vwap: nullable(number) }),
    technicals: nullable(technicals),
    patterns: withDefault(list(object({ name: text, direction: text, date: text })), []),
    synthetic: flag,
    notes: withDefault(list(text), []),
  }),
});

export const analysisEvents: Decode<{ events: AnalysisEvent[] }> = object({
  events: list(object<AnalysisEvent>({ seq: number, time: text, kind: text, message: text })),
});

export const SCAN_SORTS = ["score", "change_pct", "rsi", "volume_ratio", "symbol"] as const;
export type ScanSort = (typeof SCAN_SORTS)[number];
export const PATTERN_WAYS = ["bullish", "bearish", "neutral"] as const;
export type PatternWay = (typeof PATTERN_WAYS)[number];

export interface ScanQuery {
  trend: Trend | null;
  pattern: PatternWay | null;
  sector: string | null;
  text: string;
  sort: ScanSort;
  descending: boolean;
  offset: number;
  limit: number;
}

export interface ScanRow {
  instrument: string;
  name: string;
  sector: string;
  price: number;
  change_pct: number | null;
  score: number;
  signal: Signal;
  trend: Trend;
  rsi: number;
  volume_ratio: number | null;
  pattern: string | null;
  pattern_direction: string | null;
}

/** One page of the readings of every stock, as `harness_analysis/scan.py` sends it. */
export interface Scan {
  rows: ScanRow[];
  /** How many fit the filters. */
  total: number;
  /** How many of `stocks` have a reading. */
  read: number;
  stocks: number;
  loading: boolean;
  sectors: string[];
  session: string | null;
  price_time: string | null;
  live: boolean;
  synthetic: boolean;
  source: string;
  score_version: string;
  score_tested: boolean;
}

export const scan: Decode<Scan> = object<Scan>({
  rows: list(
    object<ScanRow>({
      instrument: text,
      name: text,
      sector: text,
      price: number,
      change_pct: nullable(number),
      score: number,
      signal: oneOf(SIGNALS),
      trend: oneOf(TRENDS),
      rsi: number,
      volume_ratio: nullable(number),
      pattern: nullable(text),
      pattern_direction: nullable(text),
    }),
  ),
  total: number,
  read: number,
  stocks: number,
  loading: flag,
  sectors: list(text),
  session: nullable(text),
  price_time: nullable(text),
  live: flag,
  synthetic: flag,
  source: text,
  score_version: text,
  score_tested: flag,
});
