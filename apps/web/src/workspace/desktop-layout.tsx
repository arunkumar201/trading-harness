import type { ReactNode } from "react";
import { useDefaultLayout } from "react-resizable-panels";

import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@/components/ui/resizable";

import { PanelTabs } from "./panel-tabs";
import { panelTitle, PanelView, type PanelId } from "./panels";
import { usePreferences } from "./preferences";

const LEFT = ["watchlist", "screener"] as const;
const DOCK = ["positions", "orders", "alerts", "backtests", "news"] as const;

export function DesktopLayout() {
  const columns = useDefaultLayout({ id: "harness.columns" });
  const centre = useDefaultLayout({ id: "harness.centre" });
  const right = useDefaultLayout({ id: "harness.right" });
  const { leftTab, setLeftTab, dockTab, setDockTab } = usePreferences();

  return (
    <ResizablePanelGroup {...columns}>
      <ResizablePanel id="left" defaultSize="19" minSize={240} maxSize="40">
        <PanelTabs label="Markets" ids={LEFT} value={leftTab} onChange={setLeftTab} />
      </ResizablePanel>
      <Handle label="Resize the market list" />
      <ResizablePanel id="centre" minSize={380}>
        <ResizablePanelGroup {...centre} orientation="vertical">
          <ResizablePanel id="chart" minSize={220}>
            <Region id="chart" />
          </ResizablePanel>
          <Handle label="Resize the chart" />
          <ResizablePanel id="dock" defaultSize="34" minSize={120}>
            <PanelTabs
              label="Account and research"
              ids={DOCK}
              value={dockTab}
              onChange={setDockTab}
            />
          </ResizablePanel>
        </ResizablePanelGroup>
      </ResizablePanel>
      <Handle label="Resize trade and chat" />
      <ResizablePanel id="right" defaultSize="23" minSize={300} maxSize="45">
        <ResizablePanelGroup {...right} orientation="vertical">
          <ResizablePanel id="trade" defaultSize="50" minSize={160}>
            <Region id="trade" header />
          </ResizablePanel>
          <Handle label="Resize the chat" />
          <ResizablePanel id="chat" minSize={200}>
            <Region id="chat" header />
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

function Region({ id, header = false }: { id: PanelId; header?: boolean }): ReactNode {
  const title = panelTitle(id);
  return (
    <section aria-label={title} className="flex h-full min-h-0 flex-col bg-card">
      {header && (
        <h2 className="flex h-8 shrink-0 items-center border-b px-3 text-sm font-medium">
          {title}
        </h2>
      )}
      <div className="min-h-0 flex-1">
        <PanelView id={id} />
      </div>
    </section>
  );
}
