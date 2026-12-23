import type { BacktestReport } from "@/api/types";
import { formatDate, formatQuantity } from "@/lib/format";

import { groupReasons } from "./reasons";

/** What became of the orders, with each reason for one that was refused or cancelled. */
export function OrdersTable({ report }: { report: BacktestReport }) {
  const { engine, figures } = report;
  if (!figures) {
    return (
      <p className="p-3 text-muted-foreground">
        {engine === "paper"
          ? "This run did not record what happened to its orders."
          : "A quick estimate sends no orders, so none could be refused or cancelled."}
      </p>
    );
  }
  const refused = groupReasons(figures.orders_refused);
  const cancelled = groupReasons(figures.orders_cancelled);
  const rows = [
    { what: "Filled", text: "", count: figures.orders_filled },
    ...refused.map((reason) => ({ what: "Refused", ...reason })),
    ...cancelled.map((reason) => ({ what: "Cancelled", ...reason })),
  ];
  return (
    <div>
      <table className="data-table">
        <caption className="px-2.5 pt-3 pb-1 text-left font-medium">
          What happened to the orders
        </caption>
        <thead>
          <tr>
            <th scope="col">Outcome</th>
            <th scope="col" className="num">
              Orders
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ what, text, count }) => (
            <tr key={`${what} ${text}`}>
              <td className="h-auto! py-1.5! wrap-anywhere whitespace-normal!">
                {what}
                {text && <span className="block text-xs text-muted-foreground">{text}</span>}
              </td>
              <td className="num align-top">{formatQuantity(count)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!refused.length && !cancelled.length && (
        <p className="px-2.5 py-1.5 text-muted-foreground">None was refused or cancelled.</p>
      )}
      {figures.stopped_on && (
        <p className="px-2.5 py-1.5">
          A risk limit stopped trading on {formatDate(figures.stopped_on)}.
        </p>
      )}
    </div>
  );
}
