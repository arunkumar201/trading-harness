import { GripVerticalIcon } from "lucide-react";
import { useState } from "react";
import { create } from "zustand";

import { cn } from "@/lib/utils";

import { usePreferences } from "./preferences";
import { COLUMNS, placeSection, SECTION_TITLE, type Column, type SectionId } from "./sections";

const useDragged = create<{ id: SectionId | null }>()(() => ({ id: null }));

const COLUMN_NAME: Record<Column, string> = {
  left: "Left column",
  centre: "Centre column",
  right: "Right column",
};
const EDGE: Record<Column, string> = {
  left: "left-0",
  centre: "left-1/2 -translate-x-1/2",
  right: "right-0",
};

/** For the mouse alone. The menu beside it does the same by keyboard and by touch. */
export function DragGrip({ id }: { id: SectionId }) {
  return (
    <span
      draggable
      aria-hidden
      data-grip={id}
      title={`Drag to move ${SECTION_TITLE[id]}`}
      className="hidden cursor-grab px-0.5 text-muted-foreground hover:text-foreground active:cursor-grabbing pointer-fine:inline"
      onDragStart={({ dataTransfer }) => {
        dataTransfer.effectAllowed = "move";
        // Firefox starts no drag without data.
        dataTransfer.setData("text/plain", SECTION_TITLE[id]);
        // A change of the page inside this event would end the drag at once in Chrome.
        requestAnimationFrame(() => useDragged.setState({ id }));
      }}
      onDragEnd={() => useDragged.setState({ id: null })}
    >
      <GripVerticalIcon className="size-3.5" />
    </span>
  );
}

/** Over a section, while another one is dragged: its upper half puts that one above, its lower half below. */
export function DropHalves({ id, column }: { id: SectionId; column: Column }) {
  const dragged = useDragged((state) => state.id);
  const next = usePreferences(({ sections }) => {
    const ids = sections[column];
    return ids[ids.indexOf(id) + 1] ?? null;
  });
  if (!dragged || dragged === id) return null;
  return (
    <div className="absolute inset-0 z-30 flex flex-col">
      <Drop to={column} before={id} label={`Above ${SECTION_TITLE[id]}`} className="flex-1" />
      <Drop to={column} before={next} label={`Below ${SECTION_TITLE[id]}`} className="flex-1" />
    </div>
  );
}

/** A place for each column that has no section now. */
export function DropColumns({ shown }: { shown: readonly Column[] }) {
  const isDragging = useDragged((state) => state.id !== null);
  if (!isDragging) return null;
  return COLUMNS.filter((column) => !shown.includes(column)).map((column) => (
    <Drop
      key={column}
      to={column}
      before={null}
      label={COLUMN_NAME[column]}
      className={cn("absolute inset-y-0 z-40 w-28 bg-card", EDGE[column])}
    />
  ));
}

function Drop({
  to,
  before,
  label,
  className,
}: {
  to: Column;
  before: SectionId | null;
  label: string;
  className: string;
}) {
  const [isOver, setIsOver] = useState(false);
  return (
    <div
      data-drop={label}
      className={cn(
        "flex items-center justify-center border border-dashed border-primary/40 bg-background/60 text-xs",
        isOver && "border-solid border-primary bg-primary/25 font-medium",
        className,
      )}
      onDragOver={(event) => {
        // Without this the browser allows no drop.
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        setIsOver(true);
      }}
      onDragLeave={() => setIsOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        const { id } = useDragged.getState();
        // The grip moves with its section, and then never hears that the drag is over.
        useDragged.setState({ id: null });
        if (id) usePreferences.getState().arrange((now) => placeSection(now, id, to, before));
      }}
    >
      <span className="pointer-events-none">{label}</span>
    </div>
  );
}
