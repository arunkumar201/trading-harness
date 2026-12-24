import { useEffect } from "react";

import { AlertWatcher } from "@/features/alerts";
import { ApprovalsPage } from "@/features/assistant-approvals";
import { MemoryPage, InstructionsPage, SkillsPage, ToolsPage } from "@/features/assistant-settings";
import { AssistantPage, useAssistantView } from "@/features/chat";
import { GoalsPage, useGoalsView } from "@/features/goals";
import { GuideBar } from "@/features/guide";
import { IntegrationWatcher } from "@/features/integrations/integration-watcher";
import { AccountFigures, StopBar } from "@/features/trading";

import { AppShell } from "./app-shell";
import { AssistantNav } from "./assistant-nav";
import { CommandPalette } from "./command-palette";
import { CustomizeDialog } from "./customize-dialog";
import { useDensity } from "./density";
import { DesktopLayout } from "./desktop-layout";
import { LayoutsDialog } from "./layouts/layouts-dialog";
import { NarrowLayout } from "./narrow-layout";
import { followOtherTabs } from "./preferences";
import { useShortcuts } from "./shortcuts";
import { ShortcutsDialog } from "./shortcuts-dialog";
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
    <AppShell
      inWorkspace
      brandAs="h1"
      banners={
        <>
          {/* What the money does stands over every view, the assistant included. */}
          <AccountFigures className="shrink-0" />
          <StopBar />
          <GuideBar />
        </>
      }
      overlays={
        <>
          <CommandPalette onSignedOut={onSignedOut} />
          <LayoutsDialog />
          <CustomizeDialog />
          <ShortcutsDialog />
          <AlertWatcher />
          <IntegrationWatcher />
        </>
      }
    >
      {assistant.isOpen || goals.isOpen ? (
        <div className="flex h-full min-h-0 flex-col">
          <AssistantNav />
          <div className="min-h-0 flex-1">
            {goals.isOpen ? (
              <GoalsPage />
            ) : assistant.page === "approvals" ? (
              <ApprovalsPage />
            ) : assistant.page === "instructions" ? (
              <InstructionsPage />
            ) : assistant.page === "tools" ? (
              <ToolsPage />
            ) : assistant.page === "skills" ? (
              <SkillsPage />
            ) : assistant.page === "memory" ? (
              <MemoryPage />
            ) : (
              <AssistantPage />
            )}
          </div>
        </div>
      ) : wide ? (
        <DesktopLayout />
      ) : (
        <NarrowLayout />
      )}
    </AppShell>
  );
}
