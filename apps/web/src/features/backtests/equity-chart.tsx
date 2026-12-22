import {
  ColorType,
  createChart,
  LineSeries,
  LineStyle,
  type IChartApi,
  type ISeriesApi,
} from "lightweight-charts";
import { useEffect, useRef, useState } from "react";

import type { EquityPoint } from "@/api/types";
import { formatCompact, formatDate, formatInrWhole } from "@/lib/format";

type Line = "net" | "gross" | "benchmark";

/** Each line has its own colour and its own dashes, so colour is not the only key. */
const LINES = [
  { key: "benchmark", title: "Benchmark", color: "--chart-ma-long", style: LineStyle.Dashed },
  { key: "gross", title: "Before costs", color: "--chart-ma-fast", style: LineStyle.Dotted },
  { key: "net", title: "After costs", color: "--primary", style: LineStyle.Solid },
] as const satisfies readonly { key: Line; title: string; color: string; style: LineStyle }[];

const LEGEND = LINES.toReversed();
const DASHES = { [LineStyle.Dashed]: "6 4", [LineStyle.Dotted]: "2 3", [LineStyle.Solid]: "" };

export function EquityChart({ points }: { points: readonly EquityPoint[] }) {
  const container = useRef<HTMLDivElement>(null);
  const [hovered, setHovered] = useState<EquityPoint | null>(null);

  useEffect(() => {
    const element = container.current;
    if (!element) return;
    const chart = createChart(element, {
      autoSize: true,
      layout: { attributionLogo: true, fontSize: 11 },
      // Low enough to fit many years into a narrow panel.
      timeScale: { minBarSpacing: 0.01 },
      rightPriceScale: { scaleMargins: { top: 0.08, bottom: 0.08 } },
      localization: { priceFormatter: (value: number) => `₹${formatCompact(value)}` },
      // The page scrolls with the wheel. Dragging and pinching still move the chart.
      handleScroll: { mouseWheel: false, vertTouchDrag: false },
      handleScale: { mouseWheel: false },
    });
    const byDate = new Map(points.map((point) => [point.date, point]));
    const series = new Map<Line, ISeriesApi<"Line">>();
    for (const { key, style } of LINES) {
      const line = chart.addSeries(LineSeries, {
        lineWidth: 2,
        lineStyle: style,
        lastValueVisible: false,
        priceLineVisible: false,
      });
      line.setData(points.map((point) => ({ time: point.date, value: point[key] })));
      series.set(key, line);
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
  }, [points]);

  const shown = hovered ?? points.at(-1);
  if (!shown) return null;
  return (
    <figure aria-label="Value of the portfolio over time" className="flex flex-col">
      <figcaption className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5 px-3 py-1.5 text-xs">
        <span className="text-muted-foreground">{formatDate(shown.date)}</span>
        {LEGEND.map(({ key, title, color, style }) => (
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
            <span className="font-medium">{formatInrWhole(shown[key])}</span>
          </span>
        ))}
      </figcaption>
      <div ref={container} className="h-44 w-full" />
    </figure>
  );
}

function paint(chart: IChartApi, series: ReadonlyMap<Line, ISeriesApi<"Line">>): void {
  const styles = getComputedStyle(document.documentElement);
  const color = (name: string) => styles.getPropertyValue(name).trim() || "#808080";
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
  for (const line of LINES) series.get(line.key)?.applyOptions({ color: color(line.color) });
}
