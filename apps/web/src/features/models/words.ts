import type { ModelStage, ModelTraining, ScoreRange, TrainedModel } from "@/api/types";
import { formatPercent } from "@/lib/format";

export const STAGES: Record<ModelStage, string> = {
  candidate: "Candidate",
  shadow: "On trial",
  active: "In use",
  retired: "Retired",
};

export const FEATURES: Record<TrainedModel["features"], string> = {
  core: "Our own inputs",
  "core+alpha158": "Our own and Alpha158 inputs",
};

export const JOB_STATES: Record<ModelTraining["state"], string> = {
  queued: "Waiting for the worker",
  running: "Running",
  done: "Done",
  failed: "Failed",
  cancelled: "Cancelled",
};

/** The simple rules that every model is compared with. */
const COMPARED: Record<string, string> = {
  lightgbm: "This model",
  base_rate: "Always the usual chance",
  linear: "Linear model",
  equal_weight: "Hold every stock",
};

export const comparedName = (name: string): string => COMPARED[name] ?? sentence(name);

export const HEADS = {
  prob_positive: "Chance of a gain",
  prob_target: "Chance of touching the target",
  prob_loss: "Chance of touching the loss level",
} as const;

export function sentence(name: string): string {
  const words = name.replaceAll("_", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const sessions = (count: number): string =>
  `${count} ${count === 1 ? "session" : "sessions"}`;

/** `h5_t0.03_l0.03` in the words of the training form. MLflow can also hold a name that isn't ours. */
export function specName(spec: string | null): string {
  const [, horizon, target, loss] = /^h(\d+)_t([\d.]+)_l([\d.]+)$/.exec(spec ?? "") ?? [];
  if (!horizon) return spec ?? "Unknown forecast";
  return `${sessions(Number(horizon))} ahead, ${share(Number(target))} or ${share(-Number(loss))}`;
}

/** A fraction as percent: 0.012 gives +1.20% */
export const share = (value: number | null | undefined, signed = true): string =>
  formatPercent(typeof value === "number" ? value * 100 : null, { signed });

export const score = (value: number | null | undefined, digits = 3): string =>
  typeof value === "number" ? value.toFixed(digits) : "–";

export const rangeOf = (
  found: ScoreRange | null,
  format: (value: number | null) => string,
): string => {
  if (!found) return "–";
  if (found.low === null || found.high === null) return `${format(found.mean)}, range unknown`;
  return `${format(found.mean)} (${format(found.low)} to ${format(found.high)})`;
};
