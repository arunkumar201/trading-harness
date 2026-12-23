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

import type { BarSeries } from "@/api/types";
import { formatPrice } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";
import { useFeed } from "@/live/hooks";

import { ChartEngine } from "./chart-engine";
import { ChartLegend, type LegendState } from "./chart-legend";
import { readColors, watchTheme } from "./colors";
import type { NewsItem } from "./news-marks";
import { useChartSettings } from "./settings";
import { TIMEFRAME_NAME } from "./time";
import type { PaperActivity } from "./trades";

const PAN_BARS = 5;
const ZOOM_STEP = 1.25;

export interface ChartHandle {
  reset: () => void;
}

interface ChartCanvasProps {
  /** Undefined while bars load. The canvas stays, so pane heights survive a change of symbol. */
  series: BarSeries | undefined;
  activity: PaperActivity | undefined;
  news: readonly NewsItem[] | undefined;
  hidden: boolean;
  ref: Ref<ChartHandle>;
}

/** The bridge between React and the chart engine. Prices reach the engine without a render. */
export function ChartCanvas({ series, activity, news, hidden, ref }: ChartCanvasProps) {
  const { quotes } = useFeed();
  const helpId = useId();
  const container = useRef<HTMLDivElement>(null);
  const engine = useRef<ChartEngine | null>(null);
  const [legend] = useState(() => createStore<LegendState>(() => ({ reading: null })));
  const style = useChartSettings((state) => state.style);
  const indicators = useChartSettings((state) => state.indicators);

  useImperativeHandle(ref, () => ({ reset: () => engine.current?.reset() }), []);

  // This effect must stay first: the ones below use the engine it creates.
  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const chart = new ChartEngine(element, {
      colors: readColors(),
      onReading: (reading) => legend.setState({ reading }),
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

  useEffect(() => {
    engine.current?.setActivity(activity ?? { trades: [], levels: [] });
  }, [activity]);

  useEffect(() => engine.current?.setNews(news ?? []), [news]);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const chart = engine.current;
    if (!chart || event.target !== event.currentTarget) return;
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const act = keyAction(event.key, chart);
    if (!act) return;
    event.preventDefault();
    act();
  };

  return (
    <div className={cn("absolute inset-0", hidden && "invisible")}>
      <p id={helpId} className="sr-only">
        Left and right arrows move, plus and minus zoom, 0 resets the view.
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
      <ChartLegend store={legend} />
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
