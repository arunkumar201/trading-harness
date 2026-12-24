import { useCallback, useState, type ReactNode } from "react";

import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";

import { AppSidebar } from "./app-sidebar";
import { DetailDrawer } from "./detail-drawer";
import { TopBar } from "./top-bar";

const SIDEBAR_STORAGE_KEY = "harness.sidebar-open";

function readSidebarOpen(): boolean {
  try {
    const raw = localStorage.getItem(SIDEBAR_STORAGE_KEY);
    return raw === null ? true : raw !== "false";
  } catch {
    return true;
  }
}

export interface AppShellProps {
  /** Workspace-specific top controls (search palette, Assistant/Goals toggles, Customize, Layouts). */
  inWorkspace?: boolean;
  /** Heading tag for the TopBar brand; SideScreen provides its own page h1. */
  brandAs?: "h1" | "span";
  /** Optional banners shown directly beneath the top bar (e.g., AccountFigures, StopBar, GuideBar). */
  banners?: ReactNode;
  /** Classes applied to the primary `<main>` region. */
  mainClassName?: string;
  mainLabelledBy?: string;
  mainTabIndex?: number;
  mainKey?: string;
  /** Optional workspace overlays (CommandPalette, dialogs, AlertWatcher). */
  overlays?: ReactNode;
  children: ReactNode;
}

/** Unified authenticated shell: collapsible sidebar + top bar + banners + main + global drawer. */
export function AppShell({
  inWorkspace = true,
  brandAs = "h1",
  banners,
  mainClassName,
  mainLabelledBy,
  mainTabIndex,
  mainKey,
  overlays,
  children,
}: AppShellProps) {
  const [sidebarOpen, setSidebarOpen] = useState(readSidebarOpen);

  const handleOpenChange = useCallback((next: boolean) => {
    setSidebarOpen(next);
    try {
      localStorage.setItem(SIDEBAR_STORAGE_KEY, String(next));
    } catch {
      // Ignore storage errors in restricted environments.
    }
  }, []);

  return (
    <SidebarProvider
      open={sidebarOpen}
      onOpenChange={handleOpenChange}
      className="h-dvh overflow-clip"
    >
      <AppSidebar />
      <SidebarInset className="min-h-0 flex-1 overflow-clip">
        <TopBar inWorkspace={inWorkspace} brandAs={brandAs} />
        {banners}
        <main
          key={mainKey}
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={mainTabIndex}
          aria-labelledby={mainLabelledBy}
          className={cn("min-h-0 flex-1", mainClassName)}
        >
          {children}
        </main>
        <DetailDrawer />
        {overlays}
      </SidebarInset>
    </SidebarProvider>
  );
}
