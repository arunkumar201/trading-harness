import { TriangleAlertIcon } from "lucide-react";

import { useBacktestReports } from "@/api/queries";
import type { BacktestRun } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";

import { compare } from "./comparison";
import { metricItems } from "./metrics";
import { warningsOf } from "./result-view";
import { setupOf } from "./setup";
import { STRATEGY_INFO } from "./strategies";
import { Warnings, type Warning } from "./warnings";

export function CompareView({ ids, onClose }: { ids: readonly string[]; onClose: () => void }) {
  const queries = useBacktestReports(ids);
  const runs = queries.flatMap(({ data }) => data ?? []);
  const failed = queries.find(({ error, data }) => error && !data);
  return (
    <div className="flex flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-3 py-1.5">
        <h3 className="font-medium">{ids.length} runs side by side</h3>
        <Button size="sm" variant="outline" onClick={onClose}>
          Back to one run
        </Button>
      </div>
      {failed ? (
        <ErrorState error={failed.error} onRetry={() => void failed.refetch()} />
      ) : runs.length < ids.length ? (
        <LoadingState label="Loading the runs to compare" />
      ) : (
        <SideBySide runs={runs} />
      )}
    </div>
  );
}

function SideBySide({ runs }: { runs: readonly BacktestRun[] }) {
  const setups = runs.map((run) => setupOf(run.report));
  const results = runs.map((run) => metricItems(run.report, compare(run.report)));
  const setup = (setups[0] ?? []).map(({ name }, row) => {
    const items = setups.flatMap((setup) => setup[row] ?? []);
    const compared = items.filter(({ mustMatch }) => mustMatch).map(({ value }) => value);
    return { name, values: items.map(({ value }) => value), clashes: new Set(compared).size > 1 };
  });
  const clashes = setup.filter((row) => row.clashes).map(({ name }) => name.toLowerCase());
  return (
    <>
      {clashes.length > 0 && (
        <div
          role="note"
          aria-label="Different tests"
          className="flex items-start gap-2 border-b bg-sample-fill px-3 py-2"
        >
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-sample" />
          <p>
            <strong className="font-medium">These runs were not tested alike.</strong> A better
            number may come from the test and not from the strategy. Different: {clashes.join(", ")}
            .
          </p>
        </div>
      )}
      <Warnings items={sharedWarnings(runs)} />
      <div
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="Comparison"
        className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">
                <span className="sr-only">What</span>
              </th>
              {runs.map(({ id, created_at, report }, i) => (
                <th key={id} scope="col" className="h-auto! py-1.5! align-top">
                  <span className="block text-foreground">
                    {runName(i)}: {STRATEGY_INFO[report.spec.strategy].title}
                  </span>
                  <span className="flex items-center gap-1.5">
                    {formatDateTime(created_at)}
                    {report.meta.synthetic && <SampleBadge label="Sample" />}
                  </span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(results[0] ?? []).map(({ name, notes }, row) => (
              <Row
                key={name}
                name={name}
                values={results.map((items) => items[row]?.value ?? "")}
                notes={notes.map((_, n) => results.map((items) => items[row]?.notes[n] ?? ""))}
                ids={runs.map(({ id }) => id)}
              />
            ))}
            {setup.map(({ name, values, clashes: differs }) => (
              <Row
                key={name}
                name={name}
                values={values}
                differs={differs}
                ids={runs.map(({ id }) => id)}
              />
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

interface RowProps {
  name: string;
  values: readonly string[];
  notes?: readonly (readonly string[])[];
  differs?: boolean;
  ids: readonly string[];
}

function Row({ name, values, notes = [], differs = false, ids }: RowProps) {
  return (
    <tr>
      <th scope="row" className="static! h-auto! py-1.5! align-top">
        {name}
        {differs && <span className="block font-semibold text-sample">Different</span>}
      </th>
      {ids.map((id, i) => (
        <td key={id} className="h-auto! max-w-64 min-w-36 py-1.5! align-top whitespace-normal!">
          <span className="block wrap-anywhere">{values[i]}</span>
          {notes.map((note) => (
            <span key={note[i]} className="block text-xs text-muted-foreground">
              {note[i]}
            </span>
          ))}
        </td>
      ))}
    </tr>
  );
}

const runName = (index: number) => `Run ${index + 1}`;

/** Each warning once, with the runs it is about. */
function sharedWarnings(runs: readonly BacktestRun[]): Warning[] {
  const about = new Map<string, string[]>();
  runs.forEach((run, i) => {
    for (const text of warningsOf(run)) about.set(text, [...(about.get(text) ?? []), runName(i)]);
  });
  return [...about].map(([text, names]) => ({
    text,
    about: names.length === runs.length ? "All runs" : names.join(", "),
  }));
}
