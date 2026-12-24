import type { ReactNode } from "react";

import { SampleBadge } from "@/components/sample-badge";
import { formatPercent, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

/** One result, drawn from the data of its tool and never from the words of the answer. */
export function ResultCard({
  title,
  synthetic,
  children,
}: {
  title: string;
  synthetic: boolean;
  children: ReactNode;
}) {
  return (
    <section
      aria-label={title}
      className="min-w-0 overflow-hidden rounded-md border bg-card text-card-foreground"
    >
      <div className="flex min-h-8 items-center justify-between gap-2 border-b px-3 py-1">
        <h3 className="min-w-0 truncate font-medium">{title}</h3>
        {synthetic && <SampleBadge />}
      </div>
      {children}
    </section>
  );
}

export function Stats({ items }: { items: readonly (readonly [string, ReactNode])[] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 px-3 py-2.5 @lg:grid-cols-4">
      {items.map(([name, value]) => (
        <div key={name} className="min-w-0">
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="font-medium break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export interface Column<Row> {
  head: string;
  cell: (row: Row) => ReactNode;
  isNumber?: boolean;
}

export function Table<Row>({
  label,
  columns,
  rows,
  rowKey,
}: {
  label: string;
  columns: readonly Column<Row>[];
  rows: readonly Row[];
  rowKey: (row: Row) => string;
}) {
  return (
    <div // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label={label}
      className="max-h-96 overflow-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <table className="data-table">
        <thead>
          <tr>
            {columns.map(({ head, isNumber }) => (
              <th key={head} scope="col" className={cn(isNumber && "num text-right!")}>
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)}>
              {columns.map(({ head, cell, isNumber }) => (
                <td key={head} className={cn(isNumber && "num")}>
                  {cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export const Change = ({ value }: { value: number | null | undefined }) => (
  <span className={toneClass(value)}>{formatPercent(value)}</span>
);

export const Note = ({ children }: { children: ReactNode }) => (
  <p className="border-t px-3 py-2 text-xs text-muted-foreground">{children}</p>
);
