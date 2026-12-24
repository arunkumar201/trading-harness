import { ApiError } from "../../client";
import {
  STRATEGIES,
  type BacktestReport,
  type BacktestRun,
  type BacktestRunSummary,
} from "../../types";
import { newId } from "../ids";
import { isRecord, JsonStore } from "../storage";

const MAX_RUNS = 12;
const strategies: readonly unknown[] = STRATEGIES;

function isRun(value: unknown): value is BacktestRun {
  if (!isRecord(value) || !isRecord(value["report"])) return false;
  const { spec, metrics, costs, equity, folds, warnings, meta } = value["report"];
  return (
    typeof value["id"] === "string" &&
    typeof value["created_at"] === "string" &&
    isRecord(spec) &&
    strategies.includes(spec["strategy"]) &&
    [metrics, costs, meta].every(isRecord) &&
    [equity, folds, warnings].every(Array.isArray)
  );
}

const areRuns = (value: unknown): value is BacktestRun[] =>
  Array.isArray(value) && value.every(isRun);

/** Finished runs, newest first. The oldest go when there are too many. */
export class BacktestRuns {
  private readonly store: JsonStore<BacktestRun[]>;
  private runs: BacktestRun[];

  constructor(storage: Storage | null) {
    this.store = new JsonStore(storage, "harness.sample.backtests", 1, areRuns);
    this.runs = this.store.load() ?? [];
  }

  add(report: BacktestReport, now: number): BacktestRun {
    const run = { id: newId("bt"), created_at: new Date(now).toISOString(), report };
    this.runs = [run, ...this.runs].slice(0, MAX_RUNS);
    this.store.save(this.runs);
    return run;
  }

  list(): BacktestRunSummary[] {
    return this.runs.map(({ id, created_at, report }) => ({
      id,
      created_at,
      strategy: report.spec.strategy,
      engine: report.engine ?? "quick",
      metrics: report.metrics,
      synthetic: report.meta.synthetic,
    }));
  }

  get(id: string): BacktestRun {
    const run = this.runs.find((item) => item.id === id);
    if (!run) throw new ApiError("backtest_not_found", "This backtest is no longer kept.", 404);
    return run;
  }
}
