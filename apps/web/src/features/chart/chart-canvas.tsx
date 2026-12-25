import {
  useEffect,
  useId,
  useImperativeHandle,
  useRef,
  useState,
  type KeyboardEvent,
  type Ref,
} from "react";
import { createStore } from "zustand/vanilla";

import type { Bar, BarSeries } from "@/api/types";
import { formatPrice } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { useFeed } from "@/live/hooks";
import { useIntents } from "@/workspace/preferences";

import { ChartEngine } from "./chart-engine";
import { ChartLegend, type LegendState } from "./chart-legend";
import { readColors, watchTheme } from "./colors";
import type { Drawing } from "./drawings/drawing";
import { PlacingStatus } from "./drawings/placing-status";
import { useSymbolDrawings } from "./drawings/store";
import { usePlacing } from "./drawings/use-placing";
import type { NewsItem } from "./news-marks";
import { useChartSettings } from "./settings";
import { TIMEFRAME_NAME } from "./time";
import type { PaperActivity, Trade } from "./trades";

const PAN_BARS = 5;
const ZOOM_STEP = 1.25;
const NO_ACTIVITY: PaperActivity = { trades: [], levels: [], notes: [] };

export interface ChartHandle {
  reset: () => void;
  canShow: (drawing: Drawing) => boolean;
  /** Changes nothing unless the one-minute chart of `symbol` is drawn. */
  correct: (symbol: string, bar: Bar) => void;
}

interface ChartCanvasProps {
  /** Undefined while bars load. The canvas stays, so pane heights survive a change of symbol. */
  series: BarSeries | undefined;
  activity: PaperActivity | undefined;
  news: readonly NewsItem[] | undefined;
  /** A trade to bring into view, once its bars are here. */
  shown: readonly Trade[] | undefined;
  hidden: boolean;
  ref: Ref<ChartHandle>;
}

/** The bridge between React and the chart engine. Prices reach the engine without a render. */
export function ChartCanvas({ series, activity, news, shown, hidden, ref }: ChartCanvasProps) {
  const { quotes } = useFeed();
  const helpId = useId();
  const container = useRef<HTMLDivElement>(null);
  const engine = useRef<ChartEngine | null>(null);
  const [legend] = useState(() => createStore<LegendState>(() => ({ reading: null })));
  const style = useChartSettings((state) => state.style);
  const indicators = useChartSettings((state) => state.indicators);

  const drawings = useSymbolDrawings(series?.symbol);
  const placing = usePlacing(engine, series?.symbol);
  const latestPlacing = useRef(placing);

  useImperativeHandle(
    ref,
    () => ({
      reset: () => engine.current?.reset(),
      canShow: (drawing) => engine.current?.canShow(drawing) ?? false,
      correct: (symbol, bar) => engine.current?.correct(symbol, bar),
    }),
    [],
  );

  // This effect must stay first: the ones below use the engine it creates.
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const chart = new ChartEngine(element, {
      colors: readColors(),
      onReading: (reading) => legend.setState({ reading }),
      onPoint: (point, pressed) => {
        const { hover, place } = latestPlacing.current;
        if (pressed) place(point);
        else hover(point);
      },
    });
    engine.current = chart;
    const recolour = () => chart.setColors(readColors());
    const stopWatching = watchTheme(recolour);
    let active = true;
    // Text drawn on a canvas before the web font is ready keeps the fallback font.
    void document.fonts?.ready.then(() => active && recolour());
    return () => {
      active = false;
      stopWatching();
      engine.current = null;
      chart.destroy();
    };
  }, [legend]);

  useEffect(() => engine.current?.setView(style, indicators), [style, indicators]);

  useEffect(() => {
    const chart = engine.current;
    if (!chart || !series) return;
    const { symbol } = series;
    chart.load(series, quotes.get(symbol));
    describe(container.current, series, chart);
    const stops = [
      quotes.subscribeRaw((quote) => quote.symbol === symbol && chart.receive(quote)),
      quotes.subscribe(symbol, () => chart.draw()),
    ];
    return () => stops.forEach((stop) => stop());
  }, [series, quotes]);

  // After the bars, which put the view on the newest ones.
  useEffect(() => {
    if (series && shown) engine.current?.showTrade(shown);
  }, [series, shown]);

  useEffect(() => {
    engine.current?.setActivity(activity ?? NO_ACTIVITY);
  }, [activity]);

  useEffect(() => engine.current?.setNews(news ?? []), [news]);

  useEffect(() => engine.current?.setDrawings(drawings), [drawings]);

  useEffect(() => {
    latestPlacing.current = placing;
  }, [placing]);

  // The points can be placed with the keyboard, so a chosen tool brings it here.
  useEffect(() => {
    if (placing.tool) container.current?.focus();
  }, [placing.tool]);

  /** Fills in the ticket. The person still reviews the order and sends it from there. */
  const tradeAction = ({ key, repeat }: KeyboardEvent): (() => void) | null => {
    const side = ({ b: "BUY", s: "SELL" } as const)[key.toLowerCase()];
    if (!side || !series || repeat || placing.tool) return null;
    return () => useIntents.getState().openTicket({ symbol: series.symbol, side });
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const chart = engine.current;
    if (!chart || event.target !== event.currentTarget) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    // Enter held down after choosing a tool must not also place its points.
    if (placing.tool && event.key === "Enter" && event.repeat) return event.preventDefault();
    const act =
      placing.keyAction(event.key, event.shiftKey) ??
      keyAction(event.key, chart) ??
      tradeAction(event);
    if (!act) return;
    event.preventDefault();
    act();
  };

  return (
    <div className={cn("absolute inset-0", hidden && "invisible")}>
      <p id={helpId} className="sr-only">
        Left and right arrows move, plus and minus zoom, 0 resets the view. B and S fill in the
        order ticket and send nothing.
      </p>
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        ref={container}
        role="application"
        aria-label="Price chart"
        aria-describedby={helpId}
        // The rule does not know that role="application" is a widget that handles its own keys.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        onKeyDown={onKeyDown}
        // Ticks don't touch the label, so bring it up to date when someone is about to hear it.
        onFocus={() => describe(container.current, series, engine.current)}
        className="absolute inset-0 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      />
      <ChartLegend store={legend} notes={(activity ?? NO_ACTIVITY).notes} />
      {series && <PlacingStatus tool={placing.tool} store={placing.store} />}
    </div>
  );
}

function keyAction(key: string, chart: ChartEngine): (() => void) | null {
  switch (key) {
    case "ArrowLeft":
      return () => chart.pan(-PAN_BARS);
    case "ArrowRight":
      return () => chart.pan(PAN_BARS);
    case "+":
    case "=":
      return () => chart.zoom(1 / ZOOM_STEP);
    case "-":
    case "_":
      return () => chart.zoom(ZOOM_STEP);
    case "0":
      return () => chart.reset();
    default:
      return null;
  }
}

function describe(
  element: HTMLElement | null,
  series: BarSeries | undefined,
  chart: ChartEngine | null,
): void {
  if (!series) return;
  const price = formatPrice(chart?.lastBar()?.close);
  element?.setAttribute(
    "aria-label",
    `${labelOf(series.symbol)} ${TIMEFRAME_NAME[series.timeframe]} chart, last price ${price}`,
  );
}
