import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type {
  ExperimentDetail,
  ExperimentRun,
  ExperimentsView,
  ModelReport,
  ModelsView,
  TrainedModel,
} from "@/api/types";
import { renderPanel, signedInAsOperator } from "@/test/render";

import { ModelsPanel } from ".";

const RANGE = { mean: 0.002, low: -0.001, high: 0.005 };
const MODEL: TrainedModel = {
  id: "lgbm-h5-0123456789abcdef0123",
  spec: "h5_t0.03_l0.03",
  horizon: 5,
  features: "core",
  is_sample: false,
  approved: false,
  stage: "candidate",
  stage_by: "asha",
  stage_reason: "Added",
  stage_at: "2026-12-22T10:00:00Z",
  created_at: "2026-12-22T10:00:00Z",
  train_start: "2022-01-03",
  train_end: "2026-12-15",
  test_sessions: 700,
  checks: 40,
  failed_checks: ["beats_momentum_after_costs", "ranks_stocks"],
  rank_correlation: RANGE,
  net_per_period: RANGE,
  moving_to: null,
};
const REPORT: ModelReport = {
  data_source: "NSE bhavcopy (local store)",
  instruments: 320,
  rows: 200_000,
  feature_count: 50,
  most_stocks: 200,
  checks: [
    { name: "real_data", passed: true, detail: "data kind is real" },
    { name: "beats_momentum_after_costs", passed: false, detail: "low end is -0.001" },
    { name: "ranks_stocks", passed: false, detail: "low end is -0.01" },
  ],
  compared: [
    {
      name: "lightgbm",
      is_model: true,
      brier_score: 0.24,
      log_loss: 0.68,
      rank_correlation: RANGE,
      net_per_period: RANGE,
    },
    {
      name: "equal_weight",
      is_model: false,
      brier_score: null,
      log_loss: null,
      rank_correlation: null,
      net_per_period: { mean: 0.003, low: null, high: null },
    },
  ],
  calibration: (["prob_positive", "prob_target", "prob_loss"] as const).map((head) => ({
    head,
    error: 0.02,
    limit: 0.05,
    groups: [{ forecast: 0.4, actual: 0.42, count: 100, low: 0.38, high: 0.46 }],
  })),
  periods: [],
  annual_net_return: 0.05,
  max_drawdown: -0.1,
  challenge: null,
};
const VIEW: ModelsView = {
  models: [MODEL],
  trainings: [],
  stage_changes: [],
  prices: {
    ready: true,
    is_sample: false,
    source: "NSE bhavcopy (local store)",
    as_of: "2026-12-23",
    detail: "",
  },
  specs: [
    { spec: "h5_t0.03_l0.03", horizon: 5, target: 0.03, loss: 0.03 },
    { spec: "h20_t0.08_l0.06", horizon: 20, target: 0.08, loss: 0.06 },
  ],
};

const on =
  (...ids: string[]): HarnessApi["getIntegrations"] =>
  async () =>
    ["lightgbm", "mlflow", "qlib"].map((id) => ({
      id,
      title: id,
      on: ids.includes(id),
      state: ids.includes(id) ? "live" : "off",
    }));

const setup = (methods: Partial<HarnessApi> = {}) =>
  renderPanel(<ModelsPanel />, {
    ...signedInAsOperator(),
    getIntegrations: on("lightgbm"),
    listModels: async () => VIEW,
    getModel: async () => ({ model: MODEL, report: REPORT }),
    ...methods,
  });

beforeEach(() => window.history.replaceState(null, "", "/"));

it("lists the models with their checks and never promotes one that failed any", async () => {
  const { user } = setup();
  await user.click(await screen.findByRole("button", { name: "5 sessions ahead" }));
  const drawer = await screen.findByRole("dialog");
  expect(await within(drawer).findByText(/can't be promoted: 2 checks failed/)).toBeVisible();
  expect(within(drawer).getByRole("button", { name: "Promote" })).toBeDisabled();
  expect(within(drawer).getByRole("list", { name: "Failed" })).toHaveTextContent(
    "Beats momentum after costs",
  );
  expect(
    within(drawer).getByRole("row", { name: /Hold every stock.*range unknown/ }),
  ).toBeVisible();
  expect(window.location.search).toContain(`model=${MODEL.id}`);
});

it("asks for a reason before it changes what a model is used for", async () => {
  const approved = { ...MODEL, approved: true, failed_checks: [] };
  const moveModel = vi.fn(async () => ({ model: approved, report: REPORT }));
  const { user } = setup({
    getModel: async () => ({ model: approved, report: REPORT }),
    moveModel,
  });
  await user.click(await screen.findByRole("button", { name: "5 sessions ahead" }));
  await user.click(await screen.findByRole("button", { name: "Promote" }));
  const form = screen.getByRole("form", { name: "Promote" });
  expect(within(form).getByRole("button", { name: "Promote" })).toBeDisabled();
  await user.type(within(form).getByLabelText(/Why/), "Passed every check");
  await user.click(within(form).getByRole("button", { name: "Promote" }));
  expect(moveModel).toHaveBeenCalledWith(MODEL.id, {
    stage: "active",
    reason: "Passed every check",
  });
});

it("starts a training and shows why one failed", async () => {
  const trainModel = vi.fn(async () => {
    throw new ApiError("conflict", "This training is waiting or running already.", 409);
  });
  const { user } = setup({
    trainModel,
    listModels: async () => ({
      ...VIEW,
      models: [],
      trainings: [
        {
          id: "t1",
          spec: "h5_t0.03_l0.03",
          horizon: 5,
          features: "core",
          state: "failed",
          by: "asha",
          asked_at: "2026-12-22T10:00:00Z",
          updated_at: "2026-12-22T10:00:00Z",
          cancel_requested: false,
          error: "The training took longer than 4 hours.",
          model: null,
          is_new: null,
        },
      ],
    }),
  });
  expect(await screen.findByText("The training took longer than 4 hours.")).toBeVisible();
  expect(screen.getByText("No model yet")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Start training" }));
  expect(trainModel).toHaveBeenCalledWith({ spec: "h5_t0.03_l0.03", features: "core" });
  expect(await screen.findByRole("alert")).toHaveTextContent("waiting or running already");
});

const run = (id: string, net: number): ExperimentRun => ({
  id,
  model: MODEL.id,
  spec: MODEL.spec,
  state: "done",
  started_at: id === "r1" ? "2026-12-20T10:00:00Z" : "2026-12-21T10:00:00Z",
  is_sample: false,
  features: "core",
  feature_count: 50,
  train_end: "2026-12-15",
  test_sessions: 700,
  brier_score: 0.24,
  rank_correlation: 0.01,
  net_per_period: net,
  net_low: net - 0.01,
  stage: "candidate",
  checks: 40,
  failed_checks: 2,
});
const RUNS: ExperimentsView = {
  experiment: "forecast-models",
  runs: [run("r2", 0.001), run("r1", 0.004)],
  attempts: { [MODEL.spec]: 37 },
  is_complete: true,
  read_at: "2026-12-22T10:00:00Z",
  problem: null,
};

it("compares runs by what differs, with the number of tries beside the best", async () => {
  const { user } = setup({
    getIntegrations: on("lightgbm", "mlflow"),
    listExperiments: async () => RUNS,
    getExperiment: async (id): Promise<ExperimentDetail> => ({
      run: RUNS.runs.find((one) => one.id === id) ?? run(id, 0),
      settings: { seed: "7", "lightgbm.trees": id === "r1" ? "200" : "400" },
      calibration_error: { prob_positive: 0.02 },
    }),
  });
  await user.click(await screen.findByRole("radio", { name: "Experiments" }));
  expect(await screen.findByText(/Best of 37 tried/)).toBeVisible();
  expect(screen.getAllByText(/5 sessions ahead, \+3\.00% or -3\.00%/)).toHaveLength(2);
  for (const box of screen.getAllByRole("checkbox")) await user.click(box);
  const compared = await screen.findByRole("region", { name: "Runs side by side" });
  await waitFor(() => expect(compared).toHaveTextContent("Setting: Lightgbm, trees"));
  expect(compared).not.toHaveTextContent("Seed");
  expect(screen.queryByRole("button", { name: "Promote" })).not.toBeInTheDocument();
});

it("says that tracking is off", async () => {
  const { user } = setup();
  await user.click(await screen.findByRole("radio", { name: "Experiments" }));
  expect(await screen.findByText("mlflow is off")).toBeVisible();
});
