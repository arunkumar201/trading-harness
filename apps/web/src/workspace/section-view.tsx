import { ChevronDownIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { OffMark } from "@/features/integrations";
import { MarketStrip } from "@/features/market";

import { useIsAllowed } from "./allowed";
import { focusPanel } from "./focus-panel";
import { PanelTabs } from "./panel-tabs";
import { panelTitle, PanelView, type PanelId } from "./panels";
import { DOCK_TABS, LEFT_TABS, RIGHT_TABS, usePreferences, type DockTab } from "./preferences";
import { SectionMenu } from "./section-menu";
import type { SectionId } from "./sections";

const VIEWS: Record<SectionId, () => ReactNode> = {
  strip: MarketStrip,
  markets: Markets,
  movers: () => <Single id="movers" />,
  chart: ChartSection,
  dock: Dock,
  trade: () => <Single id="trade" />,
  ai: Assistant,
};

export function SectionView({ id }: { id: SectionId }) {
  const View = VIEWS[id];
  return <View />;
}

function Markets() {
  const { leftTab, setLeftTab } = usePreferences();
  return (
    <PanelTabs
      label="Markets"
      ids={LEFT_TABS}
      value={leftTab}
      onChange={setLeftTab}
      actions={<SectionMenu id="markets" />}
    />
  );
}

function Assistant() {
  const { rightTab, setRightTab } = usePreferences();
  return (
    <PanelTabs
      label="AI"
      ids={RIGHT_TABS}
      value={rightTab}
      onChange={setRightTab}
      actions={<SectionMenu id="ai" />}
    />
  );
}

/** The chart has its own bar of tools, with the section's menu in it. */
function ChartSection() {
  return (
    <div data-panel="chart" tabIndex={-1} className="h-full bg-card outline-none">
      <PanelView id="chart" />
    </div>
  );
}

function Dock() {
  const { dockTab, setDockTab, dockPinned } = usePreferences();
  const allowed = DOCK_TABS.filter(useIsAllowed());
  const pinned = dockPinned.filter((id) => allowed.includes(id));
  const first = pinned[0] ?? "positions";
  // The browser may remember a tab from another version, or from someone who was an admin.
  const open = allowed.includes(dockTab) ? dockTab : first;
  const shown = pinned.includes(open) ? pinned : [...pinned, open];
  const rest = allowed.filter((id) => !shown.includes(id));
  return (
    <PanelTabs
      label="Account and research"
      ids={shown}
      value={open}
      onChange={setDockTab}
      actions={
        <>
          {rest.length > 0 && <More ids={rest} onOpen={setDockTab} />}
          <SectionMenu id="dock" />
        </>
      }
    />
  );
}

function More({ ids, onOpen }: { ids: readonly DockTab[]; onOpen: (id: DockTab) => void }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="xs" variant="ghost">
          More
          <ChevronDownIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {ids.map((id) => (
          <DropdownMenuItem
            key={id}
            onSelect={() => {
              onOpen(id);
              focusPanel(id);
            }}
          >
            <span>
              {panelTitle(id)}
              <OffMark panel={id} />
            </span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** A section with one panel and no tabs. */
function Single({ id }: { id: PanelId & SectionId }) {
  const title = panelTitle(id);
  return (
    <section
      aria-label={title}
      data-panel={id}
      tabIndex={-1}
      className="flex h-full min-h-0 flex-col bg-card outline-none"
    >
      <div className="flex h-8 shrink-0 items-center justify-between border-b bg-muted/20 pr-1.5 pl-3">
        <h2 className="text-xs font-semibold tracking-tight">{title}</h2>
        <SectionMenu id={id} />
      </div>
      <div className="min-h-0 flex-1">
        <PanelView id={id} />
      </div>
    </section>
  );
}
