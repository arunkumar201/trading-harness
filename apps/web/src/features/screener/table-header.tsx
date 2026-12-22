import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";

import { cn } from "@/lib/utils";

import { columnClass, COLUMNS } from "./columns";
import type { Sort, SortKey } from "./screen";

interface Props {
  sort: Sort;
  onSort: (sort: Sort) => void;
}

export function TableHeader({ sort, onSort }: Props) {
  return (
    <thead>
      <tr aria-rowindex={1}>
        <SortHeader id="symbol" label="Symbol" sort={sort} onSort={onSort} />
        {COLUMNS.map((column) => (
          <SortHeader
            key={column.key}
            id={column.key}
            label={column.label}
            title={column.title}
            sort={sort}
            onSort={onSort}
            className={columnClass(column, sort.key)}
          />
        ))}
        <th scope="col" className="w-8">
          <span className="sr-only">Watchlist</span>
        </th>
      </tr>
    </thead>
  );
}

interface SortHeaderProps extends Props {
  id: SortKey;
  label: string;
  title?: string | undefined;
  className?: string;
}

function SortHeader({ id, label, title, sort, onSort, className }: SortHeaderProps) {
  const active = sort.key === id;
  const Icon = sort.descending ? ArrowDownIcon : ArrowUpIcon;
  return (
    <th
      scope="col"
      aria-sort={active ? (sort.descending ? "descending" : "ascending") : undefined}
      className={cn(className, "p-0!")}
    >
      <button
        type="button"
        title={title}
        onClick={() =>
          // Numbers are read from the top down, names from A to Z.
          onSort({ key: id, descending: active ? !sort.descending : id !== "symbol" })
        }
        className={cn(
          "inline-flex h-7 w-full items-center gap-0.5 px-2 outline-none hover:text-foreground focus-visible:inset-ring-2 focus-visible:inset-ring-ring",
          id !== "symbol" && "justify-end",
          active && "font-semibold text-foreground",
        )}
      >
        {active && id !== "symbol" && <Icon aria-hidden className="size-3" />}
        {label}
        {active && id === "symbol" && <Icon aria-hidden className="size-3" />}
      </button>
    </th>
  );
}
