import {
  ColorType,
  createChart,
  CrosshairMode,
  type DeepPartial,
  type ChartOptions,
  type IChartApi,
  type MouseEventParams,
} from "lightweight-charts";

import type { Bar, Quote, Timeframe } from "@/api/types";

import { ChartModel } from "./chart-model";
import { fade, type ChartColors } from "./colors";
import type { Drawing, Point } from "./drawings/drawing";
import { barIndexAt, movePoint, priceStep, roundPrice, shapeOf } from "./drawings/geometry";
import { IndicatorPlots } from "./indicator-plots";
import { newsByBar, type NewsByBar, type NewsItem } from "./news-marks";
import { PricePlot } from "./price-plot";
import { chartTime } from "./series-data";
import type { ChartStyle, IndicatorSettings } from "./settings";
import type { StudyValues } from "./studies";
import { formatCrosshairTime, formatTick } from "./time";
import { tradeMarkers, type PaperActivity, type Trade } from "./trades";
import { carryRange, revealBar, spanRange, zoomRange, type LogicalRange } from "./view-range";

/** Wide enough to tell candles apart, so a long history opens on its newest part. */
const BAR_WIDTH = 7;

/** The bar the legend describes: the one under the pointer, or else the last one. */
export interface BarReading {
  bar: Bar;
  previousClose: number | null;
  values: StudyValues;
  timeframe: Timeframe;
  /** Titles of the news of this bar. */
  news: readonly string[];
}

export interface ChartData {
  symbol: string;
  timeframe: Timeframe;
  bars: readonly Bar[];
}

interface EngineOptions {
  colors: ChartColors;
  onReading: (reading: BarReading | null) => void;
  /** The pointer moved over the price, or was pressed there. */
  onPoint: (point: Point, pressed: boolean) => void;
}

/** Everything that touches lightweight-charts. No React in here: hooks call these methods. */
export class ChartEngine {
  private readonly chart: IChartApi;
  private readonly price: PricePlot;
  private readonly indicators: IndicatorPlots;
  private readonly onReading: EngineOptions["onReading"];
  private readonly onPoint: EngineOptions["onPoint"];
  private model: ChartModel | null = null;
  private news: readonly NewsItem[] = [];
  private newsAt: NewsByBar = new Map();
  private hovered: number | null = null;
  /** How many bars the canvas holds. The model can be ahead of it. */
  private drawn = 0;
  private shownTrade: object | null = null;
  private stale = false;

  constructor(container: HTMLElement, options: EngineOptions) {
    this.onReading = options.onReading;
    this.onPoint = options.onPoint;
    this.chart = createChart(container, {
      autoSize: true,
      localization: { locale: "en-IN", timeFormatter: this.formatTime },
      crosshair: { mode: CrosshairMode.Normal },
      timeScale: {
        barSpacing: BAR_WIDTH,
        maxBarSpacing: 60,
        rightOffset: 5,
        secondsVisible: false,
        tickMarkFormatter: (time: unknown, type: number) => formatTick(Number(time), type),
      },
      // A finger that moves up or down scrolls the page, not the price scale.
      handleScroll: { vertTouchDrag: false },
    });
    this.chart.applyOptions(colorOptions(options.colors));
    this.price = new PricePlot(this.chart, options.colors, "candles");
    this.indicators = new IndicatorPlots(this.chart, options.colors);
    this.chart.panes()[0]?.setPreserveEmptyPane(true);
    this.chart.subscribeCrosshairMove(this.onCrosshair);
    this.chart.subscribeClick(this.onClick);
  }

  setView(style: ChartStyle, indicators: IndicatorSettings): void {
    this.draw();
    this.price.setStyle(style, this.model);
    this.indicators.show(indicators, this.model);
    const volume = this.indicators.has("volume");
    this.price.setOrder(volume ? 1 : 0);
    this.chart.priceScale("right", 0).applyOptions({
      scaleMargins: { top: 0.14, bottom: volume ? 0.2 : 0.06 },
    });
  }

  /** Shows bars. The view stays where it was when it is the same chart with fresh data. */
  load({ symbol, timeframe, bars }: ChartData, latest?: Quote): void {
    const before = this.model;
    const model = new ChartModel(symbol, timeframe, bars, before);
    const scale = this.chart.timeScale();
    const range = before?.bars.length ? scale.getVisibleLogicalRange() : null;
    const same = before?.shows(model.symbol, model.timeframe) ?? false;

    this.model = model;
    this.hovered = null;
    if (latest) model.start(latest);
    scale.applyOptions({ timeVisible: model.timeframe !== "1d" && model.timeframe !== "1w" });
    this.price.setData(model);
    this.placeNews(model);
    this.indicators.setData(model);
    if (same && before && range) {
      scale.setVisibleLogicalRange(carryRange(range, before.bars, model.bars));
    } else {
      this.reset();
    }
    this.markDrawn();
    this.report();
  }

  /** A closed one-minute bar that changed takes the place of the old one, or joins the others. */
  correct(symbol: string, bar: Bar): void {
    const { model } = this;
    if (!model?.shows(symbol, "1m")) return;
    const others = model.bars.filter(({ time }) => time !== bar.time);
    const bars = [...others, bar].sort((a, b) => a.time - b.time);
    this.load({ symbol, timeframe: "1m", bars });
  }

  /** Counts every quote, also the ones that arrive between frames or in a hidden tab. */
  receive(quote: Quote): void {
    if (this.model?.apply(quote)) this.stale = true;
  }

  /**
   * Puts what was received on the canvas. Call it once a frame, and before filling a series again:
   * the chart library refuses to update a bar older than the last one it holds.
   */
  draw(): void {
    const { model, drawn } = this;
    if (!model || !this.stale) return;
    // From the last drawn bar on, because its final price may have come after it was drawn.
    for (let index = Math.max(0, drawn - 1); index < model.bars.length; index++) {
      this.price.update(model, index);
      this.indicators.update(model, index);
    }
    if (model.bars.length > drawn) this.placeNews(model);
    this.markDrawn();
    if (this.hovered === null || this.hovered >= drawn - 1) this.report();
  }

  setActivity(activity: PaperActivity): void {
    this.price.setActivity(activity, this.model);
  }

  setDrawings(drawings: readonly Drawing[]): void {
    this.price.drawings.setDrawings(drawings);
  }

  setDraft(draft: Drawing | null): void {
    this.price.drawings.setDraft(draft);
  }

  /** False when the drawing needs bars that are not loaded. */
  canShow(drawing: Drawing): boolean {
    return this.model !== null && shapeOf(drawing, this.model.bars, this.model.timeframe) !== null;
  }

  /** Moves a point by bars and price steps. With no point yet, starts at the last price. */
  movePoint(point: Point | null, bars: number, steps: number): Point | null {
    const last = this.lastBar();
    if (!this.model || !last) return null;
    if (!point) return { time: last.time, price: roundPrice(last.close) };
    const { from, to } = this.chart.timeScale().getVisibleLogicalRange() ?? { from: 0, to: 0 };
    const inView = this.model.bars.slice(Math.max(0, Math.floor(from)), Math.ceil(to) + 1);
    const price = steps * priceStep(inView);
    return movePoint(point, { bars, price }, this.model.bars, this.model.timeframe);
  }

  /** Puts the crosshair on a point and scrolls its bar into view. */
  showCursor({ time, price }: Point): void {
    if (!this.model) return;
    const { bars, timeframe } = this.model;
    const scale = this.chart.timeScale();
    const range = scale.getVisibleLogicalRange();
    const moved = range && revealBar(range, barIndexAt(time, bars, timeframe));
    if (moved && moved !== range) scale.setVisibleLogicalRange(moved);
    this.price.showCrosshair(price, chartTime(time, timeframe));
  }

  /** Brings a trade's bars into view, once: fresh data must not undo where the person went next. */
  showTrade(trade: readonly Trade[]): void {
    if (!this.model || trade === this.shownTrade) return;
    this.shownTrade = trade;
    const { bars, timeframe } = this.model;
    const at = tradeMarkers(trade, bars, timeframe).map(({ time }) =>
      barIndexAt(time, bars, timeframe),
    );
    if (!at.length) return;
    this.chart.timeScale().setVisibleLogicalRange(spanRange(Math.min(...at), Math.max(...at)));
  }

  hideCursor(): void {
    this.chart.clearCrosshairPosition();
  }

  setNews(news: readonly NewsItem[]): void {
    this.news = news;
    if (!this.model) return;
    this.placeNews(this.model);
    this.report();
  }

  setColors(colors: ChartColors): void {
    this.draw();
    this.chart.applyOptions(colorOptions(colors));
    this.price.setColors(colors, this.model);
    this.indicators.setColors(colors, this.model);
  }

  pan(bars: number): void {
    this.move(({ from, to }) => ({ from: from + bars, to: to + bars }));
  }

  /** Below 1 zooms in, above 1 zooms out. */
  zoom(factor: number): void {
    this.move((range) => zoomRange(range, factor));
  }

  /** Back to the newest bars at a readable size, with prices scaled to fit. */
  reset(): void {
    const scale = this.chart.timeScale();
    const bars = this.model?.bars.length ?? 0;
    if (bars * BAR_WIDTH < scale.width()) scale.fitContent();
    else scale.resetTimeScale();
    for (const pane of this.chart.panes()) {
      pane.priceScale("right").applyOptions({ autoScale: true });
    }
  }

  lastBar(): Bar | null {
    return this.model?.bars.at(-1) ?? null;
  }

  destroy(): void {
    this.chart.unsubscribeCrosshairMove(this.onCrosshair);
    this.chart.unsubscribeClick(this.onClick);
    this.chart.remove();
  }

  /** Also draws the marks of the orders, because the chart library takes all marks at once. */
  private placeNews(model: ChartModel): void {
    this.newsAt = newsByBar(this.news, model.bars, model.timeframe);
    this.price.setNews(this.newsAt, model);
  }

  private markDrawn(): void {
    this.drawn = this.model?.bars.length ?? 0;
    this.stale = false;
  }

  private move(next: (range: LogicalRange) => LogicalRange): void {
    const scale = this.chart.timeScale();
    const range = scale.getVisibleLogicalRange();
    if (range) scale.setVisibleLogicalRange(next(range));
  }

  private readonly formatTime = (time: unknown): string =>
    formatCrosshairTime(Number(time), this.model?.timeframe ?? "1d");

  private readonly onClick = (event: MouseEventParams): void => {
    const point = this.pointAt(event);
    if (point) this.onPoint(point, true);
  };

  /** The bar and price under the pointer. Null over an indicator's pane or outside the chart. */
  private pointAt({ logical, point, paneIndex }: MouseEventParams): Point | null {
    const bars = this.model?.bars ?? [];
    if (logical === undefined || !point || paneIndex) return null;
    const bar = bars[Math.min(bars.length - 1, Math.max(0, Math.round(logical)))];
    const price = this.price.priceAt(point.y);
    return bar && price !== null && price > 0 ? { time: bar.time, price: roundPrice(price) } : null;
  }

  private readonly onCrosshair = (event: MouseEventParams): void => {
    const point = this.pointAt(event);
    if (point) this.onPoint(point, false);
    const { logical } = event;
    const index = logical === undefined ? null : Math.round(logical);
    const inside = index !== null && index >= 0 && index < (this.model?.bars.length ?? 0);
    const hovered = inside ? index : null;
    if (hovered === this.hovered) return;
    this.hovered = hovered;
    this.report();
  };

  private report(): void {
    const { model } = this;
    const index = this.hovered ?? (model?.bars.length ?? 0) - 1;
    const bar = model?.bars[index];
    const values = model?.studies.values[index];
    if (!model || !bar || !values) return this.onReading(null);
    const previousClose = model.bars[index - 1]?.close ?? null;
    const news = this.newsAt.get(bar.time) ?? [];
    this.onReading({ bar, previousClose, values, timeframe: model.timeframe, news });
  }
}

const colorOptions = (colors: ChartColors): DeepPartial<ChartOptions> => ({
  layout: {
    background: { type: ColorType.Solid, color: colors.surface },
    textColor: colors.mutedText,
    fontFamily: colors.font,
    fontSize: 11,
    panes: { separatorColor: colors.grid, separatorHoverColor: fade(colors.crosshair, 0.3) },
    // The Apache 2.0 NOTICE of lightweight-charts asks for this link to TradingView. Keep it.
    attributionLogo: true,
  },
  grid: {
    vertLines: { color: fade(colors.grid, 0.5) },
    horzLines: { color: fade(colors.grid, 0.5) },
  },
  crosshair: {
    vertLine: { color: colors.crosshair, labelBackgroundColor: colors.mutedText },
    horzLine: { color: colors.crosshair, labelBackgroundColor: colors.mutedText },
  },
  timeScale: { borderColor: colors.grid },
  rightPriceScale: { borderColor: colors.grid },
});
