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
 * view reads them.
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
