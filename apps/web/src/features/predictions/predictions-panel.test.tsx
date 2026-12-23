import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { ForecastModel, ForecastView, TrackRecord } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { PredictionsPanel } from "./index";
import { usePredictionSettings } from "./settings";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS" });
  usePredictionSettings.setState(usePredictionSettings.getInitialState(), true);
});

const show = (methods: Partial<HarnessApi> = {}) => {
  const { getForecasts, getForecastHistory, getForecastRankings } = testApi();
  return renderPanel(<PredictionsPanel />, {
    getForecasts,
    getForecastHistory,
    getForecastRankings,
    ...methods,
  });
};

const experimental = () => screen.getByRole("switch", { name: "Rank with experimental models" });
const forecastOf = (name: string) => screen.findByRole("region", { name: `Forecast for ${name}` });
const warning = () => screen.findByRole("note", { name: "Warning" });

const VIEW: ForecastView = {
  id: "f1",
  symbol: "TCS",
  model_id: "m1",
  model_retired: false,
  horizon: 5,
  as_of: "2026-12-21",
  target_day: "2026-12-29",
  made_at: "2026-12-21T13:30:00Z",
  late: false,
  probability: 0.573,
  probability_target: 0.4,
  probability_loss: 0.2,
  target: 0.03,
  loss: 0.03,
  expected_return: 0.02,
  round_trip_cost: 0.0035,
  net_expected_return: 0.0165,
  left_out: null,
  result: "waiting",
  actual_return: null,
  synthetic: false,
};

const makeModel = ({
  track_record,
  ...extra
}: Partial<Omit<ForecastModel, "track_record">> & {
  track_record?: Partial<TrackRecord>;
} = {}): ForecastModel => ({
  id: "m1",
  stage: "active",
  approved: true,
  trained_until: "2026-06-30",
  synthetic: false,
  ...extra,
  track_record: {
    finished: 132,
    right: 71,
    right_share: 0.5379,
    gain_share: 0.52,
    sessions: 14,
    since: "2026-11-02",
    needed: 100,
    enough: true,
    waiting: 40,
    without_result: 0,
    late: 0,
    calibration: [
      {
        low: 0.5,
        high: 0.6,
        forecasts: 80,
        mean_probability: 0.55,
        gain_share: 0.5125,
        gain_low: 0.4,
        gain_high: 0.62,
      },
    ],
    ...track_record,
  },
});

/** One real model, with what a test needs to be different. */
const withModel = (model: ForecastModel, view: Partial<ForecastView> = {}) => {
  const forecast = { ...VIEW, model_retired: model.stage === "retired", ...view };
  const base = { symbol: "TCS", models: [model], synthetic: false };
  return show({
    getForecasts: async () => ({ ...base, forecasts: [forecast], without: [] }),
    getForecastHistory: async () => ({ ...base, horizon: 5, forecasts: [forecast] }),
    getForecastRankings: async () => ({
      horizon: 5,
      as_of: "2026-12-21",
      model,
      held_back: false,
      bearish_tested: false,
      bullish: [{ rank: 1, score: 1, forecast }],
      bearish: [],
      considered: 40,
      left_out: { direction_unclear: 8, return_too_small_after_costs: 31 },
      without_forecast: 2,
      synthetic: false,
    }),
  });
};

it("shows the forecast for the selected stock with its model, time and track record", async () => {
  withModel(makeModel());
  const forecast = within(await forecastOf("TCS"));
  expect(await forecast.findByText("57.30%")).toBeVisible();
  for (const label of [
    "Chance of a gain",
    "Expected return before costs",
    "After costs of 0.35%",
    "Chance of touching +3.00% on the way",
    "Chance of touching -3.00% on the way",
  ]) {
    expect(forecast.getByText(label)).toBeVisible();
  }
  expect(forecast.getByText(/Made 21 Dec, 19:00 by m1/)).toBeVisible();
  const record = forecast.getByText(/71 of its 132 finished forecasts were right \(53\.79%\)/);
  expect(record).toHaveTextContent("on 14 different days");
  expect(record).toHaveTextContent("When it said 50 to 60%, a gain followed 51.25% of 80 times.");
  // A model in use, on real prices and with enough behind it, needs no warning.
  expect(screen.queryByRole("note")).toBeNull();
  expect(screen.queryByText("Sample data")).toBeNull();
});

it("shows whether the chances fit what happened", async () => {
  withModel(makeModel());
  const record = await screen.findByRole("region", { name: "Track record of m1" });
  const row = within(record).getByRole("row", { name: /50 to 60%/ });
  expect(row).toHaveTextContent("80");
  expect(row).toHaveTextContent("55.00%");
  expect(row).toHaveTextContent("51.25%");
});

it.each([
  [{ finished: 99, right: 60, enough: false }, "60 of its 99 finished forecasts were right"],
  [
    { finished: 0, right: 0, right_share: null, gain_share: null, enough: false, calibration: [] },
    "none of this model's forecasts is finished yet",
  ],
])("says that the track record is too short: %o", async (track_record, said) => {
  withModel(makeModel({ track_record }));
  expect(await warning()).toHaveTextContent(
    `The track record is too short to judge this model: ${track_record.finished} finished forecasts, and it takes 100.`,
  );
  const forecast = await forecastOf("TCS");
  expect(forecast).toHaveTextContent("The track record is too short");
  expect(forecast).toHaveTextContent(said);
  expect(forecast).not.toHaveTextContent("When it said");
});

it("marks a retired model wherever its forecast shows", async () => {
  withModel(makeModel({ stage: "retired" }));
  expect(await warning()).toHaveTextContent("Retired model: it is not used any more.");
  const past = await screen.findByRole("region", { name: "Past forecasts for TCS" });
  for (const part of [
    await forecastOf("TCS"),
    screen.getByRole("region", { name: "Rankings" }),
    screen.getByRole("region", { name: "Track record of m1" }),
    past,
  ]) {
    expect(within(part).getByText("Retired model")).toBeVisible();
  }
});

it("marks sample data and an unproven model", async () => {
  show();
  const note = await warning();
  expect(await within(note).findByText("Sample data")).toBeVisible();
  expect(note).toHaveTextContent("It says nothing about real stocks.");
  expect(note).toHaveTextContent("On trial: this model has not been approved for use.");
  expect(note).toHaveTextContent("Experimental model");
});

it("lists past forecasts with what followed, and marks the ones of a retired model", async () => {
  show();
  const table = await screen.findByRole("table", { name: "Past forecasts for TCS" });
  const [, newest, ...older] = within(table).getAllByRole("row");
  expect(newest).toHaveTextContent("Not over yet");
  expect(newest).not.toHaveTextContent("Retired model");
  const oldest = older.at(-1);
  expect(oldest).toHaveTextContent("Retired model");
  expect(oldest).toHaveTextContent(/[+-]\d+\.\d\d%(Right|Wrong)$/);
});

it("ranks with an experimental model only when asked, and a row selects its stock", async () => {
  const { user } = show();
  expect(await screen.findByText(/No stock is ranked, because the model/)).toBeVisible();
  expect(experimental()).not.toBeChecked();
  expect(screen.queryByRole("table", { name: /Bullish/ })).toBeNull();

  await user.click(experimental());
  const bullish = await screen.findByRole("table", { name: /Bullish/ });
  expect(screen.getByRole("table", { name: /Bearish/ })).toBeVisible();

  const [first] = within(bullish).getAllByRole("button");
  const symbol = first?.title ?? "";
  await user.click(first as HTMLElement);
  expect(usePreferences.getState().symbol).toBe(symbol);
  expect(await forecastOf(symbol)).toBeVisible();
  expect(first).toHaveAttribute("aria-current", "true");
});

it("says who was left out, and why there is no bearish list", async () => {
  withModel(makeModel());
  expect(await screen.findByText(/40 stocks checked/)).toHaveTextContent(
    "Left out: 31 return too small after costs, 8 direction unclear. 2 without a forecast.",
  );
  expect(screen.getByText(/has not passed its own test for this list/)).toBeVisible();
});

it("asks again for the other horizon", async () => {
  const { getForecastRankings } = testApi();
  const rankings = vi.fn(getForecastRankings);
  const { user } = show({ getForecastRankings: rankings });
  await user.click(screen.getByRole("radio", { name: "20 sessions" }));
  expect(await screen.findByText("Chance of touching +8.00% on the way")).toBeVisible();
  expect(rankings).toHaveBeenCalledWith(20, false, expect.anything());
  expect(await warning()).toHaveTextContent("The track record is too short to judge this model");
});

it("says why a stock has no forecast", async () => {
  show({
    getForecasts: async () => ({
      symbol: "TCS",
      forecasts: [],
      without: [
        {
          model_id: "m1",
          horizon: 5,
          as_of: "2026-12-21",
          made_at: "2026-12-21T13:30:00Z",
          reason: "no trade on 2026-12-21",
        },
      ],
      models: [makeModel()],
      synthetic: false,
    }),
  });
  expect(await screen.findByText(/gave no forecast on 21 Dec/)).toHaveTextContent(
    "because of this: no trade on 2026-12-21.",
  );
});

it("says plainly when nothing is saved yet", async () => {
  const none = { symbol: "TCS", forecasts: [], models: [], synthetic: false };
  show({
    getForecasts: async () => ({ ...none, without: [] }),
    getForecastHistory: async () => ({ ...none, horizon: 5 }),
    getForecastRankings: async () => ({
      horizon: 5,
      as_of: null,
      model: null,
      held_back: false,
      bearish_tested: false,
      bullish: [],
      bearish: [],
      considered: 0,
      left_out: {},
      without_forecast: 0,
      synthetic: false,
    }),
  });
  expect(await screen.findByText("No forecast is saved for this stock.")).toBeVisible();
  expect(await screen.findByText(/No model has saved a forecast this far ahead/)).toBeVisible();
  expect(screen.queryByRole("note")).toBeNull();
});

it("shows an error where it happened and keeps the rest", async () => {
  const { user } = show({
    getForecasts: vi
      .fn<HarnessApi["getForecasts"]>()
      .mockRejectedValueOnce(new ApiError("unavailable", "A library is missing.", 503))
      .mockImplementation(testApi().getForecasts),
  });
  const forecast = await forecastOf("TCS");
  expect(await within(forecast).findByRole("alert")).toHaveTextContent("A library is missing.");
  expect(await screen.findByRole("table", { name: "Past forecasts for TCS" })).toBeVisible();
  await user.click(within(forecast).getByRole("button", { name: "Try again" }));
  expect(await within(forecast).findByText("Chance of a gain")).toBeVisible();
});

it("promises nothing", async () => {
  const { user, container } = show();
  await user.click(experimental());
  await screen.findByRole("table", { name: /Bullish/ });
  expect(container).not.toHaveTextContent(/expected profit|guaranteed/i);
  expect(container).toHaveTextContent("Forecasts are estimates and are often wrong.");
});

it("names a BSE stock as the rest of the workspace does", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  show();
  expect(await screen.findByRole("region", { name: "Forecast for TCS BSE" })).toBeVisible();
});
