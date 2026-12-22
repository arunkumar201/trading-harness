import {
  createTextWatermark,
  HistogramSeries,
  LineSeries,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ITextWatermarkPluginApi,
  type Time,
} from "lightweight-charts";

import { formatCompact, formatPrice } from "@/lib/format";

import type { ChartModel } from "./chart-model";
import { fade, type ChartColors } from "./colors";
import { valuePoint, volumePoint } from "./series-data";
import { INDICATORS, type IndicatorId, type IndicatorSettings } from "./settings";
import type { StudyKey } from "./studies";

type Source = StudyKey | "volume";

interface Part {
  source: Source;
  series: ISeriesApi<"Line"> | ISeriesApi<"Histogram">;
}

interface Plot {
  parts: Part[];
  title: ITextWatermarkPluginApi<Time> | null;
  guides: IPriceLine[];
}

/** Parts of each indicator, in drawing order. Those with a pane of their own sit below the price. */
const SOURCES: Record<IndicatorId, readonly Source[]> = {
  sma20: ["sma20"],
  sma50: ["sma50"],
  ema200: ["ema200"],
  volume: ["volume"],
  rsi: ["rsi14"],
  macd: ["histogram", "macd", "signal"],
};
const OWN_PANE = new Set<IndicatorId>(["rsi", "macd"]);
/** Height next to the price pane, which counts as 1. */
const PANE_HEIGHT = 0.28;

export const sourceColor = (source: Source, colors: ChartColors): string => {
  if (source === "sma20" || source === "signal") return colors.fast;
  if (source === "sma50" || source === "macd") return colors.slow;
  if (source === "ema200" || source === "rsi14") return colors.long;
  return colors.mutedText;
};

const QUIET = { priceLineVisible: false, crosshairMarkerVisible: false } as const;

/** Volume, averages, RSI and MACD: adds and removes their series and keeps them in step. */
export class IndicatorPlots {
  private readonly chart: IChartApi;
  private colors: ChartColors;
  private readonly plots = new Map<IndicatorId, Plot>();

  constructor(chart: IChartApi, colors: ChartColors) {
    this.chart = chart;
    this.colors = colors;
  }

  show(settings: IndicatorSettings, model: ChartModel | null): void {
    for (const { id, label } of INDICATORS) {
      const plot = this.plots.get(id);
      if (settings[id] && !plot) {
        const added = this.add(id, label);
        this.plots.set(id, added);
        if (model) this.fill(added, model);
      } else if (!settings[id] && plot) {
        plot.title?.detach();
        for (const { series } of plot.parts) this.chart.removeSeries(series);
        this.plots.delete(id);
      }
    }
    this.plots.get("volume")?.parts[0]?.series.setSeriesOrder(0);
  }

  has(id: IndicatorId): boolean {
    return this.plots.has(id);
  }

  setData(model: ChartModel): void {
    for (const plot of this.plots.values()) this.fill(plot, model);
  }

  update(model: ChartModel, index: number): void {
    for (const { parts } of this.plots.values()) {
      for (const { series, source } of parts) {
        const point = this.point(source, model, index);
        if (point) series.update(point);
      }
    }
  }

  setColors(colors: ChartColors, model: ChartModel | null): void {
    this.colors = colors;
    for (const [id, plot] of this.plots) {
      for (const { series, source } of plot.parts) {
        series.applyOptions({ color: sourceColor(source, colors) });
      }
      for (const guide of plot.guides) guide.applyOptions({ color: colors.crosshair });
      const label = INDICATORS.find((item) => item.id === id)?.label ?? "";
      plot.title?.applyOptions({ lines: [this.titleLine(label)] });
      // Volume and the MACD histogram carry a colour in each bar.
      if (model) this.fill(plot, model);
    }
  }

  private fill({ parts }: Plot, model: ChartModel): void {
    for (const { series, source } of parts) {
      series.setData(model.bars.flatMap((_, index) => this.point(source, model, index) ?? []));
    }
  }

  private point(source: Source, model: ChartModel, index: number) {
    const bar = model.bars[index];
    if (!bar) return null;
    if (source === "volume") return volumePoint(bar, model.timeframe, this.colors);
    const value = model.studies.values[index]?.[source] ?? null;
    if (source !== "histogram") return valuePoint(bar, value, model.timeframe);
    const color = fade((value ?? 0) >= 0 ? this.colors.up : this.colors.down, 0.55);
    return valuePoint(bar, value, model.timeframe, color);
  }

  private add(id: IndicatorId, label: string): Plot {
    const ownPane = OWN_PANE.has(id);
    const pane = ownPane ? this.chart.panes().length : 0;
    const parts = SOURCES[id].map((source) => ({ source, series: this.series(source, pane) }));
    const guides: IPriceLine[] = [];
    let title: Plot["title"] = null;
    const first = parts[0]?.series;
    if (ownPane && first) {
      const own = first.getPane();
      own.setStretchFactor(PANE_HEIGHT);
      title = createTextWatermark(own, {
        horzAlign: "left",
        vertAlign: "top",
        lines: [this.titleLine(label)],
      });
      if (id === "rsi") {
        guides.push(...[30, 70].map((price) => this.guide(first, price)));
        // The default margins would show values above 100, which RSI can't reach.
        first.priceScale().applyOptions({ scaleMargins: { top: 0.06, bottom: 0.06 } });
      }
    }
    return { parts, title, guides };
  }

  private series(source: Source, pane: number): Part["series"] {
    const color = sourceColor(source, this.colors);
    if (source === "volume") {
      const series = this.chart.addSeries(
        HistogramSeries,
        {
          color,
          priceScaleId: "volume",
          priceLineVisible: false,
          lastValueVisible: false,
          priceFormat: { type: "custom", formatter: formatCompact, minMove: 1 },
        },
        pane,
      );
      series.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
      return series;
    }
    const priceFormat = { type: "custom", formatter: formatPrice, minMove: 0.01 } as const;
    if (source === "histogram") {
      return this.chart.addSeries(
        HistogramSeries,
        { color, priceFormat, priceLineVisible: false, lastValueVisible: false },
        pane,
      );
    }
    return this.chart.addSeries(
      LineSeries,
      {
        ...QUIET,
        color,
        priceFormat,
        lineWidth: 1,
        lastValueVisible: source === "rsi14",
        ...(source === "rsi14" && {
          // The whole scale stays in view, so a flat RSI does not look like a wild one.
          autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
        }),
      },
      pane,
    );
  }

  private guide(series: Part["series"], price: number): IPriceLine {
    return series.createPriceLine({
      price,
      color: this.colors.crosshair,
      lineWidth: 1,
      lineStyle: LineStyle.Dashed,
      axisLabelVisible: false,
      title: "",
    });
  }

  private titleLine(text: string) {
    return { text, color: this.colors.mutedText, fontSize: 11, fontFamily: this.colors.font };
  }
}
