import { Fragment, useMemo } from "react";
import { useDefaultLayout } from "react-resizable-panels";

import { EmptyState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

import { groupRef } from "./layouts/sizes";
import { usePreferences } from "./preferences";
import { COLUMN_TITLE } from "./section-menu";
import { DropColumns, DropHalves } from "./section-drag";
import { SectionView } from "./section-view";
import {
  COLUMNS,
  DEFAULT_ARRANGEMENT,
  SECTION_TITLE,
  type Column,
  type SectionId,
} from "./sections";

/** Numbers are pixels, and text is a part of the whole in percent. */
const WIDTH = {
  left: { defaultSize: "19", minSize: 240, maxSize: "40" },
  centre: { minSize: 380 },
  right: { defaultSize: "24", minSize: 300, maxSize: "45" },
} as const;
const HEIGHT: Record<SectionId, { minSize: number; defaultSize?: string }> = {
  strip: { minSize: 28 },
  markets: { minSize: 120, defaultSize: "56" },
  movers: { minSize: 90 },
  chart: { minSize: 200, defaultSize: "62" },
  dock: { minSize: 110 },
  trade: { minSize: 310, defaultSize: "58" },
  ai: { minSize: 140 },
};

/** The sections as the person arranged them, in up to three columns. */
export function DesktopLayout() {
  const sections = usePreferences((state) => state.sections);
  const arrange = usePreferences((state) => state.arrange);
  const columns = useMemo(() => COLUMNS.filter((column) => sections[column].length), [sections]);
  return (
    <div className="flex h-full flex-col">
      {sections.top.map((id) => (
        <SectionView key={id} id={id} />
      ))}
      <div className="relative min-h-0 flex-1">
        <DropColumns shown={columns} />
        {columns.length ? (
          // The group reads its sizes once, so other columns need a new group.
          <Columns key={columns.join()} columns={columns} />
        ) : (
          <EmptyState
            title="Every section is hidden"
            action={
              <Button size="sm" onClick={() => arrange(() => DEFAULT_ARRANGEMENT)}>
                Show the usual sections
              </Button>
            }
          >
            Your watchlist, orders and settings are as they were.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

/** This browser keeps every size. What a person drags goes to their account too. */
function keepSizes(group: string, sizes: ReturnType<typeof useDefaultLayout>) {
  return {
    ...sizes,
    onLayoutChanged: ((layout, meta) => {
      sizes.onLayoutChanged(layout, meta);
      if (meta.isUserInteraction) {
        usePreferences.getState().setSize(group, meta.requestedLayout ?? layout);
      }
    }) satisfies typeof sizes.onLayoutChanged,
  };
}

function Columns({ columns }: { columns: Column[] }) {
  const sections = usePreferences((state) => state.sections);
  const sizes = useDefaultLayout({ id: "harness.columns", panelIds: columns });
  return (
    <ResizablePanelGroup {...keepSizes("columns", sizes)} groupRef={groupRef("columns")}>
      {columns.map((column, index) => (
        <Fragment key={column}>
          {index > 0 && (
            <Handle label={`Resize the ${COLUMN_TITLE[column === "centre" ? "left" : column]}`} />
          )}
          {/* With no centre the others have to fill the width between them. */}
          <ResizablePanel id={column} {...(columns.includes("centre") ? WIDTH[column] : {})}>
            <Stack key={sections[column].join()} column={column} ids={sections[column]} />
          </ResizablePanel>
        </Fragment>
      ))}
    </ResizablePanelGroup>
  );
}

/** One column: its sections from top to bottom. */
function Stack({ column, ids }: { column: Column; ids: SectionId[] }) {
  const sizes = useDefaultLayout({ id: `harness.${column}`, panelIds: ids });
  const last = ids.length - 1;
  return (
    <ResizablePanelGroup
      {...keepSizes(column, sizes)}
      groupRef={groupRef(column)}
      orientation="vertical"
    >
      {ids.map((id, index) => (
        <Fragment key={id}>
          {index > 0 && <Handle label={`Resize ${SECTION_TITLE[ids[index - 1] ?? id]}`} />}
          <ResizablePanel
            id={id}
            minSize={HEIGHT[id].minSize}
            // The usual shares fit the usual two. Any other column starts with equal parts.
            defaultSize={last === 1 && index === 0 ? HEIGHT[id].defaultSize : undefined}
          >
            <div className="relative h-full">
              <SectionView id={id} />
              <DropHalves id={id} column={column} />
            </div>
          </ResizablePanel>
        </Fragment>
      ))}
    </ResizablePanelGroup>
  );
}

function Handle({ label }: { label: string }) {
  return (
    <ResizableHandle
      aria-label={label}
      className="bg-border hover:bg-primary focus-visible:bg-primary data-[separator=active]:bg-primary"
    />
  );
}
