import type { BacktestRun } from "@/api/types";
import { formatDateTime } from "@/lib/format";

import { setupOf } from "./setup";

/** Everything needed to run the same test again. */
export function RunCard({ run }: { run: BacktestRun }) {
  const card = run.report.run_card;
  const rows = [
    ...setupOf(run.report).map(({ name, value }) => [name, value]),
    ["Run at", `${formatDateTime(run.created_at, { zoneName: true })}`],
    ["Run id", run.id],
    ...(card ? [["Result hash", card.result_hash]] : []),
  ];
  return (
    <table className="data-table">
      <caption className="px-2.5 pt-3 pb-1 text-left font-medium">Run card</caption>
      <tbody>
        {rows.map(([name, value]) => (
          <tr key={name}>
            <td className="align-top text-muted-foreground">{name}</td>
            <td className="wrap-anywhere whitespace-normal!">{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
