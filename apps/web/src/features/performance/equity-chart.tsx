import { LineStyle } from "lightweight-charts";
import { useMemo } from "react";

import type { PaperPerformance } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { formatInrWhole } from "@/lib/format";
import { toNumber } from "@/lib/money";

const LINES = [
  {
    key: "benchmark",
    title: "Benchmark",
    color: "--chart-ma-long",
    style: LineStyle.Dashed,
  },
  { key: "equity", title: "Paper account", color: "--primary", style: LineStyle.Solid },
] as const;

/** The benchmark is drawn as if it had started with the same money on the same day. */
export function EquityChart({ points }: { points: PaperPerformance["points"] }) {
  const drawn = useMemo(() => {
    const start = toNumber(points[0]?.equity ?? null);
    const base = points[0]?.benchmark;
    return points.map(({ date, equity, benchmark }) => ({
      date,
      equity: toNumber(equity),
      benchmark: start && base && benchmark !== null ? (start * benchmark) / base : null,
    }));
  }, [points]);
  return (
    <LinesChart
      label="Value of the paper account over time"
      lines={LINES}
      points={drawn}
      // Whole rupees: in lakh, most steps of a young account read the same.
      onAxis={formatInrWhole}
      inLegend={formatInrWhole}
      className="h-44"
    />
  );
}
