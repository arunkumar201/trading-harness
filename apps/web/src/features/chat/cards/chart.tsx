import { LineStyle } from "lightweight-charts";

import type { EquityPoint } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { formatCompact, formatInr, formatInrWhole, formatPrice } from "@/lib/format";

const PRICE = [
  { key: "close", title: "Close", color: "--primary", style: LineStyle.Solid },
] as const;
const EQUITY = [
  { key: "benchmark", title: "Benchmark", color: "--muted-foreground", style: LineStyle.Dashed },
  { key: "net", title: "After costs", color: "--primary", style: LineStyle.Solid },
] as const;

const axis = (value: number) => `₹${formatCompact(value)}`;

export type ChartProps =
  | { kind: "price"; points: { date: string; close: number }[] }
  | { kind: "equity"; points: EquityPoint[] };

/** Loaded on its own: the chart library is the largest part of the app. */
export default function CardChart(props: ChartProps) {
  return props.kind === "price" ? (
    <LinesChart
      label="Closing price"
      lines={PRICE}
      points={props.points}
      onAxis={formatPrice}
      inLegend={formatInr}
      className="h-44"
    />
  ) : (
    <LinesChart
      label="Value of the portfolio over time"
      lines={EQUITY}
      points={props.points}
      onAxis={axis}
      inLegend={formatInrWhole}
      className="h-44"
    />
  );
}
