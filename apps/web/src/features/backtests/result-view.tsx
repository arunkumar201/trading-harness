import { useMemo } from "react";

import type { BacktestRun, DataMeta } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { formatDate } from "@/lib/format";

import { compare } from "./comparison";
import { EquityChart } from "./equity-chart";
import { Metrics } from "./metrics";
import { STRATEGY_INFO } from "./strategies";
import { FallsTable, MonthlyTable } from "./returns-tables";
import { CostsTable, FoldsTable } from "./tables";

export function ResultView({ run }: { run: BacktestRun }) {
  const { report } = run;
  const { spec, meta } = report;
  const versus = useMemo(() => compare(report), [report]);
  const first = versus.equity[0];
  const last = versus.equity.at(-1);
  const warnings = [...new Set([...report.warnings, ...meta.issues])];
  return (
    <div className="flex flex-col">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1.5">
        <h3 className="font-medium">{STRATEGY_INFO[spec.strategy]?.title ?? spec.strategy}</h3>
        {meta.synthetic && <SampleBadge />}
        <p className="text-xs text-muted-foreground">
          {first && last && `${formatDate(first.date)} to ${formatDate(last.date)}. `}
          Lookback {spec.lookback}, holds {spec.top_n}, rebalances every {spec.rebalance_days},
          slippage {spec.slippage_bps} bps.
        </p>
      </div>
      <Metrics report={report} versus={versus} />
      <Warnings items={warnings} />
      {versus.equity.length > 0 ? (
        <EquityChart points={versus.equity} />
      ) : (
        <p className="p-3 text-muted-foreground">This run has no daily values to draw.</p>
      )}
      <div className="grid border-t @3xl:grid-cols-[3fr_2fr] @3xl:divide-x">
        <FoldsTable folds={report.folds} />
        <CostsTable costs={report.costs} />
      </div>
      <div className="grid border-t @3xl:grid-cols-[3fr_2fr] @3xl:divide-x">
        <MonthlyTable equity={versus.equity} capital={spec.initial_capital} />
        <FallsTable equity={versus.equity} capital={spec.initial_capital} />
      </div>
      <p className="px-3 py-2 text-xs text-muted-foreground">{sourceLine(meta)}</p>
    </div>
  );
}

function sourceLine({ source, as_of, adjusted }: DataMeta): string {
  const until = as_of ? `, up to ${formatDate(as_of)}` : "";
  const adjustment = adjusted ? "adjusted" : "not adjusted";
  return `Prices from ${source}${until}, ${adjustment} for splits and bonuses.`;
}

/** All of them, in full: a result without its warnings misleads. */
function Warnings({ items }: { items: readonly string[] }) {
  return (
    <div className="border-b px-3 py-1.5 text-xs">
      <p>Past results do not promise future ones.</p>
      {items.length > 0 && (
        <ul aria-label="Warnings" className="mt-1 flex list-disc flex-col gap-0.5 pl-4">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
