import {
  CandlestickSeries,
  createSeriesMarkers,
  LineSeries,
  LineStyle,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type ISeriesMarkersPluginApi,
  type Time,
} from "lightweight-charts";

import { formatPrice } from "@/lib/format";

import type { ChartModel } from "./chart-model";
import type { ChartColors } from "./colors";
import { DrawingsPlot } from "./drawings/drawings-plot";
import type { NewsByBar } from "./news-marks";
import { candlePoint, chartTime, closePoint } from "./series-data";
import type { ChartStyle } from "./settings";
import { tradeMarkers, type PaperActivity, type PriceLevel } from "./trades";

const PRICE_FORMAT = { type: "custom", formatter: formatPrice, minMove: 0.01 } as const;

type Drawn =
  | { style: "candles"; series: ISeriesApi<"Candlestick"> }
  | { style: "line"; series: ISeriesApi<"Line"> };

/** The price itself, with the paper orders, price levels and drawings that belong to it. */
export class PricePlot {
  readonly drawings: DrawingsPlot;
  private readonly chart: IChartApi;
  private colors: ChartColors;
  private drawn: Drawn;
  private markers: ISeriesMarkersPluginApi<Time>;
  private lines: IPriceLine[] = [];
  private activity: PaperActivity = { trades: [], levels: [], notes: [] };
  private news: NewsByBar = new Map();

  constructor(chart: IChartApi, colors: ChartColors, style: ChartStyle) {
    this.chart = chart;
    this.colors = colors;
    this.drawings = new DrawingsPlot(colors);
    this.drawn = this.add(style);
    this.markers = createSeriesMarkers<Time>(this.drawn.series, []);
  }

  setStyle(style: ChartStyle, model: ChartModel | null): void {
    if (style === this.drawn.style) return;
    this.markers.detach();
    this.drawn.series.detachPrimitive(this.drawings);
    this.chart.removeSeries(this.drawn.series);
    this.drawn = this.add(style);
    this.markers = createSeriesMarkers<Time>(this.drawn.series, []);
    this.lines = [];
    if (model) this.setData(model);
    this.drawLevels();
  }

  setColors(colors: ChartColors, model: ChartModel | null): void {
    this.colors = colors;
    this.drawings.setColors(colors);
    if (this.drawn.style === "candles") this.drawn.series.applyOptions(candleColors(colors));
    else this.drawn.series.applyOptions({ color: colors.primary });
    if (model) this.drawMarkers(model);
    this.drawLevels();
  }

  setActivity(activity: PaperActivity, model: ChartModel | null): void {
    this.activity = activity;
    if (model) this.drawMarkers(model);
    this.drawLevels();
  }

  setNews(news: NewsByBar, model: ChartModel): void {
    this.news = news;
    this.drawMarkers(model);
  }

  setData(model: ChartModel): void {
    const { bars, timeframe } = model;
    this.drawings.setModel(model);
    if (this.drawn.style === "candles") {
      this.drawn.series.setData(bars.map((bar) => candlePoint(bar, timeframe)));
    } else {
      this.drawn.series.setData(bars.map((bar) => closePoint(bar, timeframe)));
    }
    this.drawMarkers(model);
  }

  update(model: ChartModel, index: number): void {
    const bar = model.bars[index];
    if (!bar) return;
    if (this.drawn.style === "candles") {
      this.drawn.series.update(candlePoint(bar, model.timeframe));
    } else {
      this.drawn.series.update(closePoint(bar, model.timeframe));
    }
  }

  priceAt(y: number): number | null {
    return this.drawn.series.coordinateToPrice(y);
  }

  showCrosshair(price: number, time: Time): void {
    this.chart.setCrosshairPosition(price, time, this.drawn.series);
  }

  /** Draws the price above the volume bars and below the averages. */
  setOrder(order: number): void {
    this.drawn.series.setSeriesOrder(order);
  }

  /** Orders can wait for a bar that has not started yet, so this also runs when a bar is added. */
  drawMarkers({ bars, timeframe }: ChartModel): void {
    const trades = tradeMarkers(this.activity.trades, bars, timeframe).map(
      ({ time, side, text }) => ({
        time: chartTime(time, timeframe),
        text,
        position: side === "BUY" ? ("belowBar" as const) : ("aboveBar" as const),
        shape: side === "BUY" ? ("arrowUp" as const) : ("arrowDown" as const),
        color: side === "BUY" ? this.colors.up : this.colors.down,
      }),
    );
    const news = [...this.news].map(([time, titles]) => ({
      time: chartTime(time, timeframe),
      text: titles.length > 1 ? `News ${titles.length}` : "News",
      position: "aboveBar" as const,
      shape: "circle" as const,
      color: this.colors.primary,
    }));
    this.markers.setMarkers([...trades, ...news].sort((a, b) => a.time - b.time));
  }

  private drawLevels(): void {
    for (const line of this.lines) this.drawn.series.removePriceLine(line);
    this.lines = this.activity.levels.map(({ id, kind, price, title }) =>
      this.drawn.series.createPriceLine({
        id,
        price,
        title,
        color: this.levelColor(kind),
        lineWidth: 1,
        // What is held is a fact, and an order only a wish.
        lineStyle: kind === "position" ? LineStyle.Solid : LineStyle.Dashed,
        axisLabelVisible: true,
      }),
    );
  }

  private levelColor(kind: PriceLevel["kind"]): string {
    if (kind === "position") return this.colors.primary;
    return kind === "BUY" ? this.colors.up : this.colors.down;
  }

  private add(style: ChartStyle): Drawn {
    if (style === "candles") {
      const options = { ...candleColors(this.colors), priceFormat: PRICE_FORMAT };
      const series = this.chart.addSeries(CandlestickSeries, options, 0);
      series.attachPrimitive(this.drawings);
      return { style, series };
    }
    const options = {
      color: this.colors.primary,
      lineWidth: 2,
      priceFormat: PRICE_FORMAT,
    } as const;
    const series = this.chart.addSeries(LineSeries, options, 0);
    series.attachPrimitive(this.drawings);
    return { style, series };
  }
}

const candleColors = ({ up, down }: ChartColors) => ({
  upColor: up,
  downColor: down,
  borderUpColor: up,
  borderDownColor: down,
  wickUpColor: up,
  wickDownColor: down,
});
