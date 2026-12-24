import type { FactorDay, FactorList, FactorRun, FactorRuns, FactorTest } from "../types";
import { type Decode, flag, list, nullable, number, object, oneOf, text } from "./decode";

export const factorList = object<FactorList>({
  factors: list(object({ id: text, name: text, themes: list(text), formula: text })),
  sectors: list(text),
  horizons: list(number),
  max_stocks: number,
});

const numbers = object<Omit<FactorTest["report"], "synthetic">>({
  ic_mean: nullable(number),
  ic_ir: nullable(number),
  ic_positive_ratio: nullable(number),
  observations: number,
  t_stat: nullable(number),
  observations_non_overlapping: number,
  t_stat_non_overlapping: nullable(number),
  stocks: number,
  warnings: list(text),
});
const origin = object({ meta: object({ synthetic: flag }) });
const report: Decode<FactorTest["report"]> = (value, path) => ({
  ...numbers(value, path),
  synthetic: origin(value, path).meta.synthetic,
});

export const factorRun = object<FactorRun>({
  id: text,
  factor: text,
  horizon: number,
  sector: nullable(text),
  years: number,
  stocks: number,
  state: oneOf(["queued", "running", "done", "failed", "canceled"] as const),
  error: nullable(text),
  created_at: text,
  result: nullable(
    object<FactorTest>({
      report,
      coverage: number,
      days: list(object<FactorDay>({ date: text, ic: number, average: nullable(number) })),
    }),
  ),
});

export const factorRuns = object<FactorRuns>({ runs: list(factorRun), tried: number });
