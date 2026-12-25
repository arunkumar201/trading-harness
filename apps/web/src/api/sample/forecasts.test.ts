import { describe, expect, it } from "vitest";

import type { ForecastModel } from "../types";
import { forecastHistory, forecastRankings, stockForecasts } from "../http/forecast-shapes";
import { testApi } from "./testing";

const counted = ({ track_record: record }: ForecastModel) =>
  record.calibration.reduce((sum, group) => sum + group.forecasts, 0);

const day = (time: number) => new Date(time * 1000).toISOString().slice(0, 10);

describe("sample forecasts", () => {
  it("has every field of the API's answers and gives the same one every time", async () => {
    const api = testApi();
    const [stock, history, rankings] = await Promise.all([
      api.getForecasts("TCS", null),
      api.getForecastHistory("TCS", 5),
      api.getForecastRankings(5, true),
    ]);
    expect(stockForecasts(stock, "")).toEqual(stock);
    expect(forecastHistory(history, "")).toEqual(history);
    expect(forecastRankings(rankings, "")).toEqual(rankings);
    expect(stock.forecasts.map(({ horizon }) => horizon)).toEqual([1, 5, 10, 20]);
    expect(stock.forecasts[1]).toMatchObject({
      as_of: "2026-12-21",
      target_day: "2026-12-28",
      result: "waiting",
      synthetic: true,
    });
    expect(await testApi().getForecasts("TCS", null)).toEqual(stock);
  });

  it("counts what followed its own prices", async () => {
    const api = testApi();
    const { bars } = await api.getBars("TCS", "1d");
    const { forecasts, models } = await api.getForecastHistory("TCS", 5);
    const over = forecasts.filter(({ result }) => result !== "waiting");
    expect(over.length).toBeGreaterThan(20);
    for (const { as_of, target_day, actual_return, probability, result } of over) {
      const base = bars.findIndex(({ time }) => day(time) === as_of);
      const end = bars.findIndex(({ time }) => day(time) === target_day);
      expect(end - base).toBe(5);
      const change = (bars[end]?.close ?? 0) / (bars[base + 1]?.open ?? 1) - 1;
      expect(actual_return).toBeCloseTo(change, 5);
      expect(result).toBe(probability >= 0.5 === change > 0 ? "right" : "wrong");
    }
    for (const model of models) expect(counted(model)).toBe(model.track_record.finished);
  });

  it("has a retired model in the past, and one that is too young to judge", async () => {
    const api = testApi();
    const { forecasts, models } = await api.getForecastHistory("TCS", 5);
    expect(models.map(({ stage }) => stage).sort()).toEqual(["retired", "shadow"]);
    expect(forecasts[0]?.model_retired).toBe(false);
    expect(forecasts.at(-1)?.model_retired).toBe(true);
    const young = (await api.getForecasts("TCS", 20)).models[0]?.track_record;
    expect(young).toMatchObject({ enough: false, needed: 100, sessions: 1 });
    expect(young?.finished).toBeGreaterThan(0);
    expect(young?.finished).toBeLessThan(100);
  });

  it("ranks nothing until experimental models are allowed", async () => {
    const off = await testApi().getForecastRankings(5, false);
    expect(off).toMatchObject({ held_back: true, bullish: [], bearish: [] });
    const { bullish, bearish, left_out, considered } = await testApi().getForecastRankings(5, true);
    expect(bullish.length).toBeGreaterThan(0);
    expect(bearish.length).toBeGreaterThan(0);
    for (const { forecast } of bullish) expect(forecast.net_expected_return).toBeGreaterThan(0);
    for (const { forecast } of bearish) expect(forecast.expected_return).toBeLessThan(0);
    const scores = bullish.map(({ score }) => score);
    expect(scores).toEqual([...scores].sort((a, b) => b - a));
    const left = Object.values(left_out).reduce((sum, n) => sum + n, 0);
    expect(left + bullish.length + bearish.length).toBeLessThanOrEqual(considered);
  });

  it("answers as the API does for an unknown stock and an unknown horizon", async () => {
    const api = testApi();
    await expect(api.getForecasts("NOPE", 5)).rejects.toMatchObject({ code: "unknown_symbol" });
    expect(await api.getForecastRankings(7, true)).toMatchObject({ model: null, bullish: [] });
    expect((await api.getForecasts("TCS", 7)).forecasts).toEqual([]);
    // Only NSE listings have forecasts, as on the backend.
    expect((await api.getForecasts("BSE:TCS", 5)).forecasts).toEqual([]);
  });
});
