import { useCallback, useState, type ReactNode } from "react";

import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { useSignedOut } from "@/features/session/use-sign-out";
import { cn } from "@/lib/utils";

import { AppSidebar } from "./app-sidebar";
import { CommandPalette } from "./command-palette";
import { CustomizeDialog } from "./customize-dialog";
import { DetailDrawer } from "./detail-drawer";
import { LayoutsDialog } from "./layouts/layouts-dialog";
import { ShortcutsDialog } from "./shortcuts-dialog";
import { SampleStrip } from "./status-menu";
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
  /** Whether this is the workspace, which has the account strip. The top bar looks the same everywhere. */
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
  /** Optional workspace overlays, such as AlertWatcher. */
  overlays?: ReactNode;
  /** What a sign-out from the search box does. */
  onSignedOut?: () => void;
  children: ReactNode;
}

/** Unified authenticated shell: collapsible sidebar + top bar + banners + main + global drawer. */
export function AppShell({
  inWorkspace = false,
  brandAs = "h1",
  banners,
  mainClassName,
  mainLabelledBy,
  mainTabIndex,
  mainKey,
  overlays,
  onSignedOut,
  children,
}: AppShellProps) {
  const signedOut = useSignedOut();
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
        <TopBar brandAs={brandAs} accountBelow={inWorkspace} />
        {!inWorkspace && <SampleStrip />}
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
        <CommandPalette onSignedOut={onSignedOut ?? signedOut} />
        <LayoutsDialog />
        <CustomizeDialog />
        <ShortcutsDialog />
        {overlays}
      </SidebarInset>
    </SidebarProvider>
  );
}
