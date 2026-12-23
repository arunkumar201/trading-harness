import { useDefaultLayout } from "react-resizable-panels";

import { useIsAdmin } from "@/api/roles";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

import { PanelTabs } from "./panel-tabs";
import { panelTitle, PanelView, type PanelId } from "./panels";
import { usePreferences } from "./preferences";
import { groupRef } from "./layouts/sizes";

const LEFT = ["watchlist", "screener"] as const;
const DOCK = [
  "positions",
  "performance",
  "orders",
  "risk",
  "alerts",
  "predictions",
  "backtests",
  "research",
  "news",
  "audit",
  "data",
] as const;
const ADMIN_DOCK = [...DOCK, "admin"] as const;

export function DesktopLayout() {
  const columns = useDefaultLayout({ id: "harness.columns" });
  const centre = useDefaultLayout({ id: "harness.centre" });
  const right = useDefaultLayout({ id: "harness.right" });
  const isAdmin = useIsAdmin();
  const { leftTab, setLeftTab, dockTab, setDockTab } = usePreferences();

  return (
    <ResizablePanelGroup {...columns} groupRef={groupRef("columns")}>
      <ResizablePanel id="left" defaultSize="19" minSize={240} maxSize="40">
        <PanelTabs label="Markets" ids={LEFT} value={leftTab} onChange={setLeftTab} />
      </ResizablePanel>
      <Handle label="Resize the market list" />
      <ResizablePanel id="centre" minSize={380}>
        <ResizablePanelGroup {...centre} groupRef={groupRef("centre")} orientation="vertical">
          <ResizablePanel id="chart" minSize={220}>
            <div data-panel="chart" tabIndex={-1} className="h-full outline-none">
              <PanelView id="chart" />
            </div>
          </ResizablePanel>
          <Handle label="Resize the chart" />
          <ResizablePanel id="dock" defaultSize="34" minSize={120}>
            <PanelTabs
              label="Account and research"
              ids={isAdmin ? ADMIN_DOCK : DOCK}
              // The browser may remember this tab from someone who was an admin.
              value={dockTab === "admin" && !isAdmin ? "positions" : dockTab}
              onChange={setDockTab}
            />
          </ResizablePanel>
        </ResizablePanelGroup>
      </ResizablePanel>
      <Handle label="Resize trade and chat" />
      <ResizablePanel id="right" defaultSize="23" minSize={300} maxSize="45">
        <ResizablePanelGroup {...right} groupRef={groupRef("right")} orientation="vertical">
          <ResizablePanel id="trade" defaultSize="57" minSize={160}>
            <Region id="trade" />
          </ResizablePanel>
          <Handle label="Resize the chat" />
          <ResizablePanel id="chat" minSize={200}>
            <Region id="chat" />
          </ResizablePanel>
        </ResizablePanelGroup>
      </ResizablePanel>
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

function Region({ id }: { id: PanelId }) {
  const title = panelTitle(id);
  return (
    <section
      aria-label={title}
      data-panel={id}
      tabIndex={-1}
      className="flex h-full min-h-0 flex-col bg-card outline-none"
    >
      <h2 className="flex h-8 shrink-0 items-center border-b px-3 text-sm font-medium">{title}</h2>
      <div className="min-h-0 flex-1">
        <PanelView id={id} />
      </div>
    </section>
  );
}
