import type { SeriesAttachedParameter, Time } from "lightweight-charts";
import { expect, it, vi } from "vitest";

import { ChartModel } from "../chart-model";
import type { ChartColors } from "../colors";
import { day, makeBar } from "../fixtures";
import type { Drawing } from "./drawing";
import { DrawingsPlot } from "./drawings-plot";

const COLORS = { text: "#111111", surface: "#ffffff", font: "Test" } as ChartColors;
const DAYS = ["2026-12-21", "2026-12-22", "2026-12-23"];
const at = (date: number, price: number) => ({ time: day(DAYS[date] ?? ""), price });

const TREND: Drawing = { id: "t", kind: "trend", from: at(0, 100), to: at(2, 120) };
const LEVEL: Drawing = { id: "l", kind: "level", price: 110 };
const RANGE: Drawing = { id: "r", kind: "range", from: at(0, 100), to: at(1, 110) };

/** A plot on a chart where a bar is `zoom` pixels wide and a rupee is one pixel high. */
function plotOn() {
  const view = { zoom: 10 };
  const context = {
    save: vi.fn(),
    restore: vi.fn(),
    beginPath: vi.fn(),
    moveTo: vi.fn(),
    lineTo: vi.fn(),
    stroke: vi.fn(),
    arc: vi.fn(),
    fill: vi.fn(),
    strokeRect: vi.fn(),
    fillRect: vi.fn(),
    fillText: vi.fn(),
    setLineDash: vi.fn(),
  };
  const plot = new DrawingsPlot(COLORS);
  plot.attached({
    chart: { timeScale: () => ({ logicalToCoordinate: (index: number) => index * view.zoom }) },
    series: { priceToCoordinate: (price: number) => 1000 - price },
    requestUpdate: vi.fn(),
  } as unknown as SeriesAttachedParameter<Time>);
  plot.setModel(
    new ChartModel(
      "TCS",
      "1d",
      DAYS.map((date) => makeBar(day(date), 100)),
    ),
  );
  const draw = () => {
    const target = {
      useMediaCoordinateSpace: (run: (scope: object) => void) =>
        run({ context, mediaSize: { width: 300, height: 1000 } }),
    };
    for (const pane of plot.paneViews()) pane.renderer()?.draw(target as never);
  };
  return { plot, context, draw, view };
}

it("draws a trend line between its bars, also after a zoom", () => {
  const { plot, context, draw, view } = plotOn();
  plot.setDrawings([TREND]);
  draw();
  expect(context.moveTo).toHaveBeenLastCalledWith(0, 900);
  expect(context.lineTo).toHaveBeenLastCalledWith(20, 880);
  view.zoom = 25;
  draw();
  expect(context.lineTo).toHaveBeenLastCalledWith(50, 880);
});

it("draws a level across the chart with its price on the axis", () => {
  const { plot, context, draw } = plotOn();
  plot.setDrawings([LEVEL, TREND]);
  draw();
  expect(context.moveTo).toHaveBeenCalledWith(0, 890);
  expect(context.lineTo).toHaveBeenCalledWith(300, 890);
  expect(plot.priceAxisViews().map((label) => [label.text(), label.coordinate()])).toEqual([
    ["110.00", 890],
  ]);
});

it("draws a range as a box that says how far the price goes", () => {
  const { plot, context, draw } = plotOn();
  plot.setDrawings([RANGE]);
  draw();
  expect(context.strokeRect).toHaveBeenCalledWith(0, 890, 10, 10);
  expect(context.fillText).toHaveBeenCalledWith("+10.00 (+10.00%)", 0, 886);
});

it("dashes only the drawing that is not finished", () => {
  const { plot, context, draw } = plotOn();
  plot.setDrawings([LEVEL]);
  draw();
  expect(context.setLineDash).not.toHaveBeenCalled();
  plot.setDraft(TREND);
  draw();
  expect(context.setLineDash).toHaveBeenCalledOnce();
});
