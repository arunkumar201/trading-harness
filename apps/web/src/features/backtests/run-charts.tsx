import { LineStyle } from "lightweight-charts";
import { useMemo } from "react";

import type { EquityPoint } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { formatCompact, formatInrWhole, formatPercent } from "@/lib/format";

import { drawdowns } from "./comparison";

/** Each line has its own colour and its own dashes, so colour is not the only key. */
const BENCHMARK = {
  key: "benchmark",
  title: "Benchmark",
  color: "--chart-ma-long",
  style: LineStyle.Dashed,
} as const;
const BEFORE_COSTS = {
  key: "gross",
  title: "Before costs",
  color: "--chart-ma-fast",
  style: LineStyle.Dotted,
} as const;
const AFTER_COSTS = {
  key: "net",
  title: "After costs",
  color: "--primary",
  style: LineStyle.Solid,
} as const;

const EQUITY_LINES = [BENCHMARK, BEFORE_COSTS, AFTER_COSTS];
const FALL_LINES = [BENCHMARK, AFTER_COSTS];

const rupeeAxis = (value: number) => `₹${formatCompact(value)}`;
const asPercent = (value: number | null) => formatPercent(value);

export function EquityChart({ points }: { points: readonly EquityPoint[] }) {
  return (
    <LinesChart
      label="Value of the portfolio over time"
      lines={EQUITY_LINES}
      points={points}
      onAxis={rupeeAxis}
      inLegend={formatInrWhole}
      className="h-44"
    />
  );
}

/** How far the portfolio and the benchmark were below their own highest value so far. */
export function DrawdownChart({ points }: { points: readonly EquityPoint[] }) {
  const falls = useMemo(() => {
    const net = drawdowns(points.map((point) => point.net));
    const benchmark = drawdowns(points.map((point) => point.benchmark));
    return points.map(({ date }, i) => ({
      date,
      net: (net[i] ?? 0) * 100,
      benchmark: (benchmark[i] ?? 0) * 100,
    }));
  }, [points]);
  return (
    <LinesChart
      label="Fall from the highest value so far"
      lines={FALL_LINES}
      points={falls}
      onAxis={asPercent}
      inLegend={asPercent}
      className="h-28"
    />
  );
}
