import { Columns3Icon } from "lucide-react";
import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { usePreferences } from "@/workspace/preferences";

/** The columns that the person chose for a table. Null while it shows as many as fit. */
export const useColumns = (table: string): string[] | null =>
  usePreferences((state) => state.columns[table]) ?? null;

/**
 * Which columns a table shows. Stand it and the table inside an element with `data-columns-of`, and
 * give each `th` that can be chosen a `data-column`.
 */
export function ColumnPicker({
  table,
  columns,
}: {
  table: string;
  columns: readonly { key: string; label: string }[];
}) {
  const chosen = useColumns(table);
  const setColumns = usePreferences((state) => state.setColumns);
  const trigger = useRef<HTMLButtonElement>(null);
  const [fitting, setFitting] = useState<string[]>([]);
  const shown = chosen ?? fitting;

  const look = () => {
    const heads =
      trigger.current
        ?.closest(`[data-columns-of="${table}"]`)
        ?.querySelectorAll<HTMLElement>("th[data-column]") ?? [];
    setFitting(
      [...heads]
        .filter((head) => getComputedStyle(head).display !== "none")
        .flatMap(({ dataset }) => dataset["column"] ?? []),
    );
  };

  return (
    <DropdownMenu onOpenChange={(open) => open && look()}>
      <DropdownMenuTrigger asChild>
        <Button
          ref={trigger}
          size="xs"
          variant="ghost"
          aria-label="Choose columns"
          title="Choose columns"
          className="text-muted-foreground"
        >
          <Columns3Icon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuCheckboxItem
          checked={chosen === null}
          onSelect={(event) => event.preventDefault()}
          onCheckedChange={(on) => setColumns(table, on ? null : shown)}
        >
          As many as fit
        </DropdownMenuCheckboxItem>
        <DropdownMenuSeparator />
        {columns.map(({ key, label }) => (
          <DropdownMenuCheckboxItem
            key={key}
            checked={shown.includes(key)}
            // The menu stays open, so several can be changed in one go.
            onSelect={(event) => event.preventDefault()}
            onCheckedChange={(on) =>
              setColumns(
                table,
                columns
                  .filter((column) => (column.key === key ? on : shown.includes(column.key)))
                  .map((column) => column.key),
              )
            }
          >
            {label}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
