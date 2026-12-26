import {
  ColorType,
  createChart,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
} from "lightweight-charts";
import { useDisplay } from "@/lib/display";
import { useEffect, useRef, useState } from "react";

import { resolveCssColor } from "@/features/chart/colors";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

/** Give each line its own dashes as well as its own colour, so colour is not the only key. */
export interface Line<Key extends string> {
  key: Key;
  title: string;
  color: string;
  style: LineStyle;
}

const DASHES: Partial<Record<LineStyle, string>> = {
  [LineStyle.Dashed]: "6 4",
  [LineStyle.Dotted]: "2 3",
};

interface LinesChartProps<Key extends string> {
  label: string;
  /** Drawn in this order, so the last one is on top. The legend starts with it. */
  lines: readonly Line<Key>[];
  /** A null value leaves a gap. */
  points: readonly ({ date: string } & Record<Key, number | null>)[];
  onAxis: (value: number) => string;
  inLegend: (value: number | null) => string;
  className: string;
}

/** Daily values as lines, with a legend that reads out the day under the pointer. */
export function LinesChart<Key extends string>(props: LinesChartProps<Key>) {
  // The canvas keeps the texts that it drew, so another number style needs a new one.
  return <Drawn key={useDisplay((state) => state.numbers)} {...props} />;
}

function Drawn<Key extends string>({
  label,
  lines,
  points,
  onAxis,
  inLegend,
  className,
}: LinesChartProps<Key>) {
  const container = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState<(typeof points)[number] | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const chart = createChart(element, {
      autoSize: true,
      layout: { attributionLogo: true, fontSize: 11 },
      // Low enough to fit many years into a narrow panel.
      timeScale: { minBarSpacing: 0.01 },
      rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0.08 } },
      localization: { priceFormatter: onAxis },
      // The page scrolls with the wheel. Dragging and pinching still move the chart.
      handleScroll: { mouseWheel: false, vertTouchDrag: false },
      handleScale: { mouseWheel: false },
    });
    const byDate = new Map(points.map((point) => [point.date, point]));
    const series = new Map<Line<Key>, ISeriesApi<"Line">>();
    for (const drawn of lines) {
      const line = chart.addSeries(LineSeries, {
        lineWidth: 2,
        lineStyle: drawn.style,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      line.setData(
        points.map((point) => {
          const value: number | null = point[drawn.key];
          return value === null ? { time: point.date } : { time: point.date, value };
        }),
      );
      series.set(drawn, line);
    }
    paint(chart, series);
    chart.timeScale().fitContent();
    chart.subscribeCrosshairMove(({ time }) =>
      setHovered(typeof time === "string" ? (byDate.get(time) ?? null) : null),
    );
    // The theme is a class on <html>, and the canvas can't read CSS variables by itself.
    const theme = new MutationObserver(() => paint(chart, series));
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => {
      theme.disconnect();
      chart.remove();
    };
  }, [points, lines, onAxis]);

  const shown = hovered ?? points.at(-1);
  if (!shown) return null;
  return (
    <figure aria-label={label} className="flex flex-col">
      <figcaption className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 px-3 py-1.5 text-xs">
        <span className="font-medium">{label}</span>
        <span className="text-muted-foreground">{formatDate(shown.date)}</span>
        {lines.toReversed().map(({ key, title, color, style }) => (
          <span key={key} className="inline-flex items-center gap-1.5 whitespace-nowrap">
            <svg aria-hidden width="18" height="8">
              <line
                x1="0"
                x2="18"
                y1="4"
                y2="4"
                strokeWidth="2"
                strokeDasharray={DASHES[style]}
                style={{ stroke: `var(${color})` }}
              />
            </svg>
            <span className="text-muted-foreground">{title}</span>
            <span className="font-medium">{inLegend(shown[key])}</span>
          </span>
        ))}
      </figcaption>
      <div ref={container} className={cn("w-full", className)} />
    </figure>
  );
}

function paint(chart: IChartApi, series: ReadonlyMap<{ color: string }, ISeriesApi<"Line">>): void {
  const styles = getComputedStyle(document.documentElement);
  const color = (name: string) => resolveCssColor(styles.getPropertyValue(name), "#808080");
  const border = color("--border");
  chart.applyOptions({
    layout: {
      background: { type: ColorType.Solid, color: "transparent" },
      textColor: color("--muted-foreground"),
      fontFamily: getComputedStyle(document.body).fontFamily,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: border } },
    rightPriceScale: { borderColor: border },
    timeScale: { borderColor: border },
  });
  for (const [line, drawn] of series) drawn.applyOptions({ color: color(line.color) });
}
