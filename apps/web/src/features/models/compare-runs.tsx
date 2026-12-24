import { useQueries } from "@tanstack/react-query";

import { errorMessage } from "@/api/client";
import type { ExperimentDetail } from "@/api/types";
import { useApi } from "@/api/context";
import { Button } from "@/components/ui/button";
import { formatDateTime } from "@/lib/format";

import { experimentQuery } from "./queries";
import { FEATURES, HEADS, score, sentence, share, specName } from "./words";

interface Props {
  ids: readonly string[];
  onRemove: (id: string) => void;
}

/** The scores of up to four runs side by side, and only the settings in which they differ. */
export function CompareRuns({ ids, onRemove }: Props) {
  const api = useApi();
  const results = useQueries({ queries: ids.map((id) => experimentQuery(api, id)) });
  const found = results.flatMap(({ data }) => (data ? [data] : []));
  const failed = results.find(({ error }) => error)?.error;
  const names = [...new Set(found.flatMap(({ settings }) => Object.keys(settings)))].toSorted();
  const differing = names.filter(
    (name) => new Set(found.map(({ settings }) => settings[name])).size > 1,
  );
  const scores: [string, (one: ExperimentDetail) => string][] = [
    ["Forecast", ({ run }) => specName(run.spec)],
    ["Inputs", ({ run }) => FEATURES[run.features]],
    ["Trained to", ({ run }) => run.train_end ?? "–"],
    ["Return per trade, after costs", ({ run }) => share(run.net_per_period)],
    ["Low end of its range", ({ run }) => share(run.net_low)],
    ["Rank correlation", ({ run }) => score(run.rank_correlation)],
    ["Error (lower is better)", ({ run }) => score(run.brier_score, 4)],
    ...Object.entries(HEADS).map(([head, title]): [string, (one: ExperimentDetail) => string] => [
      `Gap, ${title.toLowerCase()}`,
      ({ calibration_error }) => score(calibration_error[head]),
    ]),
  ];
  return (
    <section aria-label="Compare runs" className="border-b">
      {failed && (
        <p role="alert" className="px-3 py-1.5">
          {errorMessage(failed)}
        </p>
      )}
      <div
        role="region"
        aria-label="Runs side by side"
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <table className="data-table">
          <caption className="px-2.5 pt-2 pb-1 text-left font-medium">Side by side</caption>
          <thead>
            <tr>
              <th scope="col">
                <span className="sr-only">Value</span>
              </th>
              {found.map(({ run }) => (
                <th key={run.id} scope="col">
                  {formatDateTime(run.started_at)}{" "}
                  <Button size="xs" variant="ghost" onClick={() => onRemove(run.id)}>
                    Remove
                  </Button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {scores.map(([title, read]) => (
              <tr key={title}>
                <th scope="row" className="static! font-normal">
                  {title}
                </th>
                {found.map((one) => (
                  <td key={one.run.id}>{read(one)}</td>
                ))}
              </tr>
            ))}
            {found.length > 1 &&
              differing.map((name) => (
                <tr key={name}>
                  <th scope="row" className="static! font-normal">
                    Setting: {sentence(name.replaceAll(".", ", "))}
                  </th>
                  {found.map(({ run, settings }) => (
                    <td key={run.id}>{settings[name] ?? "–"}</td>
                  ))}
                </tr>
              ))}
          </tbody>
        </table>
      </div>
      {found.length > 1 && differing.length === 0 && (
        <p className="px-3 py-1.5 text-muted-foreground">These runs have the same settings.</p>
      )}
    </section>
  );
}
