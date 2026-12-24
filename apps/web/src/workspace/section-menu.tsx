import { EllipsisIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

import { usePreferences } from "./preferences";
import { DragGrip } from "./section-drag";
import {
  COLUMNS,
  hideSection,
  moveSection,
  regionOf,
  SECTION_TITLE,
  shiftSection,
  type Column,
  type SectionId,
} from "./sections";

export const COLUMN_TITLE: Record<Column, string> = {
  left: "left column",
  centre: "centre column",
  right: "right column",
};

/** Moves or hides the section that it stands in. */
export function SectionMenu({ id }: { id: SectionId }) {
  const sections = usePreferences((state) => state.sections);
  const arrange = usePreferences((state) => state.arrange);
  const region = regionOf(sections, id);
  if (!region) return null;
  const at = sections[region].indexOf(id);
  return (
    <span className="inline-flex items-center">
      <DragGrip id={id} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="icon-xs" variant="ghost" aria-label={`Arrange ${SECTION_TITLE[id]}`}>
            <EllipsisIcon aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {at > 0 && (
            <DropdownMenuItem onSelect={() => arrange((now) => shiftSection(now, id, -1))}>
              Move up
            </DropdownMenuItem>
          )}
          {at < sections[region].length - 1 && (
            <DropdownMenuItem onSelect={() => arrange((now) => shiftSection(now, id, 1))}>
              Move down
            </DropdownMenuItem>
          )}
          {COLUMNS.filter((column) => column !== region).map((column) => (
            <DropdownMenuItem
              key={column}
              onSelect={() => arrange((now) => moveSection(now, id, column))}
            >
              Move to the {COLUMN_TITLE[column]}
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => arrange((now) => hideSection(now, id))}>
            Hide
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </span>
  );
}
