import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { ServicesData } from "@/api/types";
import { renderPanel } from "@/test/render";
import { labelOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { PredictionsPanel } from "./index";
import { usePredictionSettings } from "./settings";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS" });
  usePredictionSettings.setState(usePredictionSettings.getInitialState(), true);
});

const show = (runTool: HarnessApi["runTool"] = testApi().runTool) =>
  renderPanel(<PredictionsPanel />, { runTool });

const experimental = () => screen.getByRole("switch", { name: "Rank with experimental models" });

it("shows the forecast for the selected stock with its warnings", async () => {
  show();
  const forecast = await screen.findByRole("region", { name: "Forecast for TCS" });
  for (const label of [
    "Expected return before costs",
    "After costs of 0.35%",
    "Chance of a gain",
    "Chance of touching +3.00% on the way",
    "Chance of touching -3.00% on the way",
  ]) {
    expect(await within(forecast).findByText(label)).toBeVisible();
  }
  const warning = screen.getByRole("note", { name: "Warning" });
  expect(warning).toHaveTextContent(/SAMPLE DATA: .*EXPERIMENTAL MODEL: /);
  expect(warning).toHaveTextContent("Sample data");
  expect(warning).not.toHaveTextContent("expected return");
});

it("ranks with an experimental model only when asked, and a row selects its stock", async () => {
  const { user } = show();
  expect(await screen.findByText(/No stock is ranked, because the model/)).toBeVisible();
  expect(experimental()).not.toBeChecked();
  expect(screen.queryByRole("table")).toBeNull();

  await user.click(experimental());
  const bullish = await screen.findByRole("table", { name: /Bullish/ });
  expect(screen.getByRole("table", { name: /Bearish/ })).toBeVisible();
  expect(screen.getByRole("note")).toHaveTextContent("EXPERIMENTAL MODEL");

  const [first] = within(bullish).getAllByRole("button");
  const symbol = first?.title ?? "";
  await user.click(first as HTMLElement);
  expect(usePreferences.getState().symbol).toBe(symbol);
  expect(
    await screen.findByRole("region", { name: `Forecast for ${labelOf(symbol)}` }),
  ).toBeVisible();
  expect(first).toHaveAttribute("aria-current", "true");
});

it("asks again for the other horizon", async () => {
  const runTool = vi.fn(testApi().runTool);
  const { user } = show(runTool);
  await user.click(screen.getByRole("radio", { name: "20 sessions" }));
  expect(await screen.findByText("Chance of touching +8.00% on the way")).toBeVisible();
  expect(runTool).toHaveBeenCalledWith(
    "get_stock_rankings",
    { horizon: 20, allow_experimental: false },
    expect.anything(),
  );
});

it("says plainly that no stock passed, and shows a warning it doesn't know in full", async () => {
  const data = {
    as_of_session: "2026-12-21",
    bullish: [],
    bearish: [],
    considered: 50,
    rejected: { direction_unclear: 8, return_too_small_after_costs: 42 },
    note: "No stock passed the limits for this session.",
    model_status: "approved",
    model_id: null,
    data_kind: null,
  };
  show(async (name) => {
    if (name === "get_stock_forecast") {
      throw new ApiError("tool_error", "No real forecast is saved for NSE:TCS.", 400);
    }
    const summary = "NEW WARNING: the prices are late. Something else.";
    return { summary, data, source: "x", as_of: null, synthetic: false };
  });
  expect(await screen.findAllByText(/That is a normal answer/)).toHaveLength(2);
  expect(screen.getByText(/50 stocks checked/)).toHaveTextContent(
    "Left out: 42 return too small after costs, 8 direction unclear.",
  );
  expect(await screen.findByText("No real forecast is saved for NSE:TCS.")).toBeVisible();
  expect(screen.getByRole("note")).toHaveTextContent("NEW WARNING: the prices are late.");
  expect(screen.queryByText("Sample data")).toBeNull();
});

it("says when the backend doesn't have predictions", async () => {
  show(() => Promise.reject(new ApiError("not_found", "There is no tool with that name.", 404)));
  expect(await screen.findByText("The backend doesn't have predictions yet.")).toBeVisible();
});

it("names the field when the answer has another shape", async () => {
  show(async () => ({ summary: "", data: {}, source: "x", as_of: null, synthetic: false }));
  expect(await screen.findByText(/can't read \(field data\.bullish\)/)).toBeVisible();
});

it("shows which checks the model failed and that no forecast has a result yet", async () => {
  show();
  const checks = await screen.findByRole("region", { name: "Model checks" });
  expect(await within(checks).findByText("Passed 0 of 1 release checks.")).toBeVisible();
  expect(within(checks).getByText("real data")).toBeInTheDocument();
  const record = screen.getByRole("region", { name: "Track record" });
  expect(await within(record).findByText(/No forecast is on record yet/)).toBeVisible();
});

it("shows how earlier forecasts turned out, with the limits of the figures", async () => {
  const overall = {
    total: 80,
    n: 40,
    unresolved: 0,
    pending: 40,
    late: 0,
    warnings: ["The 40 forecasts end on only 1 different days."],
    hit_rate: 0.45,
    hit_rate_ci95: { low: 0.307, high: 0.602 },
    base_rate: 0.5,
    brier_score: 0.2534,
    mean_net_return: -0.004,
  };
  const { runTool } = testApi();
  const spy = vi.fn(async (name: string, args: object) => {
    const answer = await runTool(name, args);
    return name === "get_forecast_scorecard"
      ? { ...answer, data: { scorecard: { overall } } }
      : answer;
  });
  show(spy);
  const record = await screen.findByRole("region", { name: "Track record" });
  expect(await within(record).findByText("45.00%")).toBeVisible();
  expect(record).toHaveTextContent("on sample prices");
  expect(record).toHaveTextContent("80 forecasts on record, 40 with a result, 40 waiting");
  expect(record).toHaveTextContent("likely 30.70% to 60.20%");
  expect(record).toHaveTextContent("-0.40%");
  expect(record).toHaveTextContent("end on only 1 different days");
  expect(spy).toHaveBeenCalledWith(
    "get_forecast_scorecard",
    { horizon_sessions: 5, is_sample: true, decision: null },
    expect.anything(),
  );
});

it("says how far the backend is while the first forecasts are being made", async () => {
  const detail = "Sample forecasts are being made. The first ones take a few minutes.";
  const prediction = { name: "prediction", title: "", health: "degraded", detail, tools: [] };
  renderPanel(<PredictionsPanel />, {
    runTool: () =>
      Promise.reject(
        new ApiError("tool_error", "No sample forecasts are saved for horizon 5.", 400),
      ),
    getServices: async () => ({ services: [prediction] }) as unknown as ServicesData,
  });
  expect(await screen.findByText("There are no forecasts yet.")).toBeVisible();
  expect(await screen.findByText(detail)).toBeVisible();
  expect(screen.getByRole("radio", { name: "20 sessions" })).toBeVisible();
});

it("says why a list is kept back, and doesn't call it a normal empty one", async () => {
  const data = {
    as_of_session: "2026-12-21",
    bullish: [],
    bearish: [],
    considered: 50,
    rejected: {},
    note: "0 bullish of 50 stocks passed.  The bearish list is not shown because this model has not passed its own test for it.",
    model_status: "approved",
  };
  show(async (name) => {
    if (name === "get_stock_forecast") throw new ApiError("tool_error", "None is saved.", 400);
    return { summary: data.note, data, source: "x", as_of: null, synthetic: false };
  });
  expect(await screen.findByText(/^The bearish list is not shown because/)).toBeVisible();
  expect(screen.getAllByText(/That is a normal answer/)).toHaveLength(1);
  expect(screen.queryByText(/expected fall/)).toBeNull();
});

it("names a BSE stock as the rest of the workspace does", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  show();
  expect(await screen.findByRole("region", { name: "Forecast for TCS BSE" })).toBeVisible();
});
