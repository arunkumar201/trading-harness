import { useEffect } from "react";

import { AlertWatcher } from "@/features/alerts";
import { AssistantPage, useAssistantView } from "@/features/chat";
import { GoalsPage, useGoalsView } from "@/features/goals";
import { GuideBar } from "@/features/guide";
import { IntegrationWatcher } from "@/features/integrations/integration-watcher";
import { AccountFigures, StopBar } from "@/features/trading";

import { CommandPalette } from "./command-palette";
import { CustomizeDialog } from "./customize-dialog";
import { useDensity } from "./density";
import { DesktopLayout } from "./desktop-layout";
import { LayoutsDialog } from "./layouts/layouts-dialog";
import { NarrowLayout } from "./narrow-layout";
import { ShortcutsDialog } from "./shortcuts-dialog";
import { useShortcuts } from "./shortcuts";
import { TopBar } from "./top-bar";
import { followOtherTabs } from "./preferences";
import { useMediaQuery } from "./use-media-query";
import { useUrlSync } from "./use-url-sync";
import { useWatchlistSync } from "./use-watchlist-sync";
import { useWorkspaceSync } from "./use-workspace-sync";

export function Workspace({ onSignedOut }: { onSignedOut: () => void }) {
  const wide = useMediaQuery("(min-width: 1024px)");
  const isReady = useUrlSync(wide);
  useEffect(followOtherTabs, []);
  useWatchlistSync();
  useWorkspaceSync();
  useDensity();
  useShortcuts();
  const assistant = useAssistantView();
  const goals = useGoalsView();
  if (!isReady) return null;
  return (
    // Clipped and not hidden: a hidden overflow still scrolls when something inside gets focus.
    <div className="flex h-dvh flex-col overflow-clip">
      <TopBar />
      {/* What the money does stands over every view, the assistant included. */}
      <AccountFigures className="shrink-0" />
      <StopBar />
      <GuideBar />
      <main className="min-h-0 flex-1">
        {assistant.isOpen ? (
          <AssistantPage />
        ) : goals.isOpen ? (
          <GoalsPage />
        ) : wide ? (
          <DesktopLayout />
        ) : (
          <NarrowLayout />
        )}
      </main>
      <CommandPalette onSignedOut={onSignedOut} />
      <LayoutsDialog />
      <CustomizeDialog />
      <ShortcutsDialog />
      <AlertWatcher />
      <IntegrationWatcher />
    </div>
  );
}
