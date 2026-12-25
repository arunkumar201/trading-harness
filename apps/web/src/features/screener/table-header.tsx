import { SortHeader } from "@/components/sort-header";

import { columnClass, type Column } from "./columns";
import type { Sort } from "./screen";

interface Props {
  columns: readonly Column[];
  isChosen: boolean;
  sort: Sort;
  onSort: (sort: Sort) => void;
}

export function TableHeader({ columns, isChosen, sort, onSort }: Props) {
  return (
    <thead>
      <tr aria-rowindex={1}>
        <SortHeader id="symbol" label="Symbol" isText sort={sort} onSort={onSort} />
        {columns.map((column) => (
          <SortHeader
            key={column.key}
            id={column.key}
            label={column.label}
            title={column.title}
            isText={column.isText}
            sort={sort}
            onSort={onSort}
            className={columnClass(column, sort.key, isChosen)}
          />
        ))}
        <th scope="col" className="w-8">
          <span className="sr-only">Watchlist</span>
        </th>
      </tr>
    </thead>
  );
}
