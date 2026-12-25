import type { LeadRecordRow, LeadResult } from "@/api/types";
import { formatDate, formatInr, formatPercent, toneClass } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

/** One row for each past lead, in the order they were saved. */
export function RecordTable({
  rows,
  horizons,
}: {
  rows: readonly LeadRecordRow[];
  horizons: readonly number[];
}) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  return (
    <table className="data-table" aria-label="Past leads">
      <thead>
        <tr>
          <th scope="col">Lead</th>
          {horizons.map((horizon) => (
            <th key={horizon} scope="col" className="num px-2!">
              {horizon} <abbr title="sessions">sess.</abbr>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          const symbol = toKey(row.instrument_id);
          const label = labelOf(symbol);
          return (
            <tr key={`${row.day} ${row.instrument_id}`} className="align-top">
              <td className="py-1! whitespace-normal!">
                <button
                  type="button"
                  aria-label={`Open chart of ${label}`}
                  title={row.name || undefined}
                  onClick={() => setSymbol(symbol)}
                  className="rounded-xs text-left font-semibold wrap-anywhere underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {label}
                </button>
                <p className="text-muted-foreground">
                  {formatDate(row.day)} at {formatInr(row.close)}
                </p>
                <p className="text-muted-foreground">{limitText(row)}</p>
              </td>
              {horizons.map((horizon) => (
                <td key={horizon} className="num px-2! py-1!">
                  <Result result={row.results.find((result) => result.horizon === horizon)} />
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** What became of the price that would prove the lead wrong. */
function limitText({ broken, invalid_below, results }: LeadRecordRow): string {
  const limit = formatInr(invalid_below);
  if (broken === null) return `Wrong under ${limit}, not checked yet`;
  if (broken) return `Fell under ${limit}`;
  return results.some(({ status }) => status === "open")
    ? `Over ${limit} so far`
    : `Stayed over ${limit}`;
}

function Result({ result }: { result: LeadResult | undefined }) {
  if (!result) return <span className="text-muted-foreground">–</span>;
  if (result.status !== "done") {
    return (
      <span className="text-muted-foreground">
        {result.status === "open" ? "Not over" : "No result"}
      </span>
    );
  }
  return (
    <>
      <p className={toneClass(result.return_pct)}>{formatPercent(result.return_pct)}</p>
      <p className="text-2xs text-muted-foreground">Average {formatPercent(result.average_pct)}</p>
    </>
  );
}
