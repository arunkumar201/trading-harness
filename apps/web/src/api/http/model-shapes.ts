import type {
  ExperimentDetail,
  ExperimentRun,
  ExperimentsView,
  ModelDetail,
  ModelReport,
  ModelsView,
  ModelTraining,
  ScoreRange,
  TrainedModel,
} from "../types";
import { type Decode, flag, list, nullable, number, object, oneOf, record, text } from "./decode";

const stage = oneOf(["candidate", "shadow", "active", "retired"] as const);
const features = oneOf(["core", "core+alpha158"] as const);
const jobState = oneOf(["queued", "running", "done", "failed", "cancelled"] as const);
const range = object<ScoreRange>({
  mean: nullable(number),
  low: nullable(number),
  high: nullable(number),
});

const model = object<TrainedModel>({
  id: text,
  spec: text,
  horizon: number,
  features,
  is_sample: flag,
  approved: flag,
  stage,
  stage_by: text,
  stage_reason: text,
  stage_at: text,
  created_at: text,
  train_start: text,
  train_end: text,
  test_sessions: nullable(number),
  checks: nullable(number),
  failed_checks: list(text),
  rank_correlation: nullable(range),
  net_per_period: nullable(range),
  moving_to: nullable(stage),
});

export const training = object<ModelTraining>({
  id: text,
  spec: text,
  horizon: number,
  features,
  state: jobState,
  by: text,
  asked_at: text,
  updated_at: text,
  cancel_requested: flag,
  error: nullable(text),
  model: nullable(text),
  is_new: nullable(flag),
});

export const modelsView = object<ModelsView>({
  models: list(model),
  trainings: list(training),
  stage_changes: list(
    object({
      model: text,
      stage,
      state: jobState,
      by: text,
      asked_at: text,
      error: nullable(text),
    }),
  ),
  prices: object({
    ready: flag,
    is_sample: flag,
    source: text,
    as_of: nullable(text),
    detail: text,
  }),
  specs: list(object({ spec: text, horizon: number, target: number, loss: number })),
});

const report = object<ModelReport>({
  data_source: text,
  instruments: number,
  rows: number,
  feature_count: number,
  most_stocks: nullable(number),
  checks: list(object({ name: text, passed: flag, detail: text })),
  compared: list(
    object({
      name: text,
      is_model: flag,
      brier_score: nullable(number),
      log_loss: nullable(number),
      rank_correlation: nullable(range),
      net_per_period: nullable(range),
    }),
  ),
  calibration: list(
    object({
      head: oneOf(["prob_positive", "prob_target", "prob_loss"] as const),
      error: nullable(number),
      limit: number,
      groups: list(
        object({
          forecast: number,
          actual: number,
          count: number,
          low: nullable(number),
          high: nullable(number),
        }),
      ),
    }),
  ),
  periods: list(
    object({
      test_start: text,
      test_end: text,
      test_forecasts: number,
      rank_correlation: nullable(number),
      net_per_period: nullable(number),
    }),
  ),
  annual_net_return: nullable(number),
  max_drawdown: nullable(number),
  challenge: nullable(
    object({
      sessions: number,
      challenger_net: nullable(number),
      core_net: nullable(number),
      net_gain: range,
    }),
  ),
});

export const modelDetail = object<ModelDetail>({ model, report: nullable(report) });

/** Every value of a record in one shape. */
const valuesOf =
  <T>(item: Decode<T>): Decode<Record<string, T>> =>
  (given, path) =>
    Object.fromEntries(
      Object.entries(record(given, path)).map(([key, value]) => [
        key,
        item(value, `${path}.${key}`),
      ]),
    );

const run = object<ExperimentRun>({
  id: text,
  model: nullable(text),
  spec: nullable(text),
  state: oneOf(["done", "failed", "running"] as const),
  started_at: text,
  is_sample: flag,
  features,
  feature_count: nullable(number),
  train_end: nullable(text),
  test_sessions: nullable(number),
  brier_score: nullable(number),
  rank_correlation: nullable(number),
  net_per_period: nullable(number),
  net_low: nullable(number),
  stage: nullable(stage),
  checks: nullable(number),
  failed_checks: nullable(number),
});

export const experimentsView = object<ExperimentsView>({
  experiment: text,
  runs: list(run),
  attempts: valuesOf(number),
  is_complete: flag,
  read_at: text,
  problem: nullable(text),
});

export const experimentDetail = object<ExperimentDetail>({
  run,
  settings: valuesOf(text),
  calibration_error: valuesOf(nullable(number)),
});
