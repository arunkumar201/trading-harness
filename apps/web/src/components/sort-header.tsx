import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";

import type { SortBy } from "@/lib/sort-param";
import { cn } from "@/lib/utils";

interface Props<Key extends string> {
  id: Key;
  label: string;
  title?: string | undefined;
  /** Text stands on the left and starts from A. Numbers stand on the right and start from the top. */
  isText?: boolean | undefined;
  /** Null while the rows are in no chosen order. */
  sort: SortBy<Key> | null;
  onSort: (sort: SortBy<Key>) => void;
  className?: string;
}

/** The head of a column that a press sorts by, and a second press turns round. */
export function SortHeader<Key extends string>({
  id,
  label,
  title,
  isText = false,
  sort,
  onSort,
  className,
}: Props<Key>) {
  const active = sort?.key === id;
  const Icon = sort?.descending ? ArrowDownIcon : ArrowUpIcon;
  return (
    <th
      scope="col"
      data-column={id}
      aria-sort={active ? (sort.descending ? "descending" : "ascending") : undefined}
      className={cn(className, "p-0!")}
    >
      <button
        type="button"
        title={title}
        onClick={() => onSort({ key: id, descending: active ? !sort.descending : !isText })}
        className={cn(
          "inline-flex h-7 w-full items-center gap-0.5 px-2 outline-none hover:text-foreground focus-visible:inset-ring-2 focus-visible:inset-ring-ring",
          !isText && "justify-end",
          active && "font-semibold text-foreground",
        )}
      >
        {active && !isText && <Icon aria-hidden className="size-3" />}
        {label}
        {active && isText && <Icon aria-hidden className="size-3" />}
      </button>
    </th>
  );
}
