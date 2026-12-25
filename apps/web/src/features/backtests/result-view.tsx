import { PanelRightOpenIcon } from "lucide-react";
import { useMemo, useRef } from "react";

import type { BacktestRun } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";
import { openDrawer } from "@/workspace/drawer-store";

import { compare } from "./comparison";
import { Metrics } from "./metrics";
import { OrdersTable } from "./orders-table";
import { PeriodsTable } from "./periods-table";
import { FallsTable, MonthlyTable } from "./returns-tables";
import { RunCard } from "./run-card";
import { DrawdownChart, EquityChart } from "./run-charts";
import { engineWords, STRATEGY_INFO } from "./strategies";
import { CostsTable, FoldsTable } from "./tables";
import { TradesTable } from "./trades-table";
import { Warnings } from "./warnings";

export const warningsOf = ({ report }: BacktestRun): string[] => [
  ...new Set([...report.warnings, ...report.meta.issues]),
];

/** Warnings first, then the results, so that nobody reads a number without them. */
export function ResultView({ run }: { run: BacktestRun }) {
  const { report } = run;
  const { spec, meta } = report;
  const versus = useMemo(() => compare(report), [report]);
  const first = versus.equity[0];
  const last = versus.equity.at(-1);
  const warnings = warningsOf(run);
  const note = useRef<HTMLDivElement>(null);
  return (
    <div className="flex flex-col">
      <div className="sticky top-0 z-10 flex flex-wrap items-center gap-x-3 gap-y-1 border-b bg-card px-3 py-1.5">
        <h3 className="font-medium">{STRATEGY_INFO[spec.strategy].title}</h3>
        <p className="text-xs">{engineWords(report.engine)}</p>
        {meta.synthetic && <SampleBadge />}
        {warnings.length > 0 && (
          // Stays in view with the heading, for someone who has scrolled past the warnings.
          <Button
            size="sm"
            variant="link"
            className="h-auto p-0 text-xs"
            onClick={() => note.current?.focus()}
          >
            {warnings.length === 1 ? "1 warning" : `${warnings.length} warnings`}
          </Button>
        )}
        {first && last && (
          <p className="text-xs text-muted-foreground">
            {formatDate(first.date)} to {formatDate(last.date)}
          </p>
        )}
        <Button
          size="xs"
          variant="ghost"
          className="ml-auto text-muted-foreground"
          onClick={() => openDrawer("backtest", run.id)}
        >
          <PanelRightOpenIcon aria-hidden />
          Inspect
        </Button>
      </div>
      <Warnings ref={note} items={warnings.map((text) => ({ text }))} />
      <Metrics report={report} versus={versus} />
      <PeriodsTable report={report} />
      {versus.equity.length > 0 ? (
        <>
          <EquityChart points={versus.equity} />
          <DrawdownChart points={versus.equity} />
        </>
      ) : (
        <p className="p-3 text-muted-foreground">This run has no daily values to draw.</p>
      )}
      <div className="grid border-t @3xl:grid-cols-[3fr_2fr] @3xl:divide-x">
        <FoldsTable folds={report.folds} />
        <FallsTable equity={versus.equity} capital={spec.initial_capital} />
      </div>
      <div className="border-t">
        <MonthlyTable equity={versus.equity} capital={spec.initial_capital} />
      </div>
      <div className="grid border-t @3xl:grid-cols-2 @3xl:divide-x">
        <CostsTable costs={report.costs} />
        <OrdersTable report={report} />
      </div>
      <div className="border-t">
        <TradesTable report={report} />
      </div>
      <div className="border-t">
        <RunCard run={run} />
      </div>
    </div>
  );
}
