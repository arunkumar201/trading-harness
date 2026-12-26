import { LineStyle } from "lightweight-charts";
import { useCallback } from "react";

import type { EquityPoint } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { formatCompact, formatInrWhole, formatMoney, formatPriceIn } from "@/lib/format";

const PRICE = [
  { key: "close", title: "Close", color: "--primary", style: LineStyle.Solid },
] as const;
const EQUITY = [
  { key: "benchmark", title: "Benchmark", color: "--muted-foreground", style: LineStyle.Dashed },
  { key: "net", title: "After costs", color: "--primary", style: LineStyle.Solid },
] as const;

const axis = (value: number) => `₹${formatCompact(value)}`;

export type ChartProps =
  | { kind: "price"; currency: string; points: { date: string; close: number }[] }
  | { kind: "equity"; points: EquityPoint[] };

/** Loaded on its own: the chart library is the largest part of the app. */
export default function CardChart(props: ChartProps) {
  if (props.kind === "price") return <PriceChart {...props} />;
  return (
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

function PriceChart({ currency, points }: Extract<ChartProps, { kind: "price" }>) {
  // The same function each time, because a new one makes the chart draw itself again.
  const onAxis = useCallback((value: number) => formatPriceIn(currency, value), [currency]);
  return (
    <LinesChart
      label="Closing price"
      lines={PRICE}
      points={points}
      onAxis={onAxis}
      inLegend={(value) => formatMoney(value, currency)}
      className="h-44"
    />
  );
}
