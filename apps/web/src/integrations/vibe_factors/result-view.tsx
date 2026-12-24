import { LineStyle } from "lightweight-charts";

import { errorMessage } from "@/api/client";
import { useRefusal } from "@/api/roles";
import type { FactorDay, FactorState, FactorTest } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDate } from "@/lib/format";

import { isUnderWay, useCancelFactorRun, useFactorRun } from "./queries";

export const STATE_WORDS: Record<FactorState, string> = {
  queued: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  canceled: "Stopped",
};
/** Harvey, Liu and Zhu: with so many factors tried by everyone, 2 is too easy a bar. */
const CLEAR = 3;

export function ResultView({ id, tried }: { id: string; tried: number }) {
  const { data: run, error, refetch } = useFactorRun(id);
  const refusal = useRefusal("trader", "Stopping a test");
  const cancel = useCancelFactorRun();
  if (!run) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the test" />;
  }
  return (
    <article className="flex flex-col gap-3 px-3 py-2">
      <header>
        <h3 className="flex flex-wrap items-center gap-2 font-medium">
          {run.factor}
          {run.result?.report.synthetic && <SampleBadge />}
        </h3>
        <p className="text-xs text-muted-foreground">
          Return over the next {run.horizon} {run.horizon === 1 ? "session" : "sessions"},{" "}
          {run.stocks} stocks
          {run.sector && ` in ${run.sector}`}, {run.years} {run.years === 1 ? "year" : "years"} of
          prices
        </p>
      </header>
      <p role="status" className={run.result ? "sr-only" : undefined}>
        {STATE_WORDS[run.state]}
        {run.error && `. ${run.error}`}
      </p>
      {isUnderWay(run) && (
        <div>
          <Button
            size="sm"
            variant="outline"
            disabled={cancel.isPending || refusal !== null}
            onClick={() => cancel.mutate(run.id)}
          >
            Stop this test
          </Button>
          {cancel.error && (
            <p role="alert" className="text-destructive">
              {errorMessage(cancel.error)}
            </p>
          )}
        </div>
      )}
      {run.result && <Result result={run.result} tried={tried} />}
    </article>
  );
}

const decimals = (value: number | null, places = 3): string =>
  value === null ? "–" : value.toFixed(places);
const share = (value: number | null): string =>
  value === null ? "–" : `${(value * 100).toFixed(0)}%`;

function Result({ result, tried }: { result: FactorTest; tried: number }) {
  const { report, coverage, days } = result;
  const t = report.t_stat_non_overlapping;
  const isClear = t !== null && Math.abs(t) >= CLEAR;
  const figures: [string, string, string][] = [
    ["Average rank IC", decimals(report.ic_mean), "0 is no link. 0.03 is already a lot"],
    [
      "Honest t-stat",
      decimals(t, 2),
      `From ${report.observations_non_overlapping} periods that don't overlap`,
    ],
    [
      "Plain t-stat",
      decimals(report.t_stat, 2),
      `Too high: its ${report.observations} periods overlap`,
    ],
    ["Days it was right", share(report.ic_positive_ratio), "Days with an IC above 0"],
    ["IC ratio", decimals(report.ic_ir, 2), "Average over its own spread"],
    ["Coverage", share(coverage), "Stocks and days with a value"],
  ];
  return (
    <>
      <p role="note" className="border-l-2 border-primary pl-2">
        <strong className="font-medium">
          {isClear ? "This is unlikely to be chance alone." : "This could easily be chance."}
        </strong>{" "}
        {tried > 1 &&
          `You have tested ${tried} factors. The more you try, the likelier one looks good by luck. `}
        It is a record of the past, not a forecast.
      </p>
      <dl className="grid grid-cols-[repeat(auto-fit,minmax(9rem,1fr))] gap-2">
        {figures.map(([label, value, about]) => (
          <div key={label} className="rounded-sm border p-2">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="font-medium tabular-nums">{value}</dd>
            <dd className="text-xs text-muted-foreground">{about}</dd>
          </div>
        ))}
      </dl>
      <LinesChart
        label="Average rank IC over 60 sessions"
        lines={LINES}
        points={days}
        onAxis={(value) => value.toFixed(2)}
        inLegend={(value) => decimals(value)}
        className="h-44"
      />
      <MonthTable days={days} />
      {report.warnings.length > 0 && (
        <ul aria-label="Warnings" className="list-disc pl-4 text-muted-foreground">
          {report.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
    </>
  );
}

const LINES = [
  {
    key: "average",
    title: "60-session average IC",
    color: "--primary",
    style: LineStyle.Solid,
  },
] as const;

/** The same record in words and numbers, for whoever can't use the chart. */
function MonthTable({ days }: { days: readonly FactorDay[] }) {
  const months = new Map<string, number[]>();
  for (const { date, ic } of days) {
    const month = date.slice(0, 7);
    months.set(month, [...(months.get(month) ?? []), ic]);
  }
  return (
    <details>
      <summary className="cursor-pointer text-xs text-muted-foreground">Month by month</summary>
      <table className="data-table">
        <caption className="sr-only">Average rank IC of each month</caption>
        <thead>
          <tr>
            <th scope="col">Month</th>
            <th scope="col" className="text-right">
              Average IC
            </th>
            <th scope="col" className="text-right">
              Sessions
            </th>
          </tr>
        </thead>
        <tbody>
          {[...months].toReversed().map(([month, values]) => (
            <tr key={month}>
              <th scope="row" className="font-normal">
                {formatDate(`${month}-01`).replace(/^\d+ /, "")}
              </th>
              <td className="text-right tabular-nums">
                {decimals(values.reduce((sum, value) => sum + value, 0) / values.length)}
              </td>
              <td className="text-right tabular-nums">{values.length}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}
