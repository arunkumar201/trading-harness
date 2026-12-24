import {
  LayoutDashboardIcon,
  MoonIcon,
  SearchIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SunIcon,
  TargetIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { SignedInAs } from "@/features/session/signed-in-as";
import { TradingControls } from "@/features/trading";

import { openDialog } from "./dialogs";
import { openLayouts } from "./layouts/dialog-store";
import { openPalette } from "./palette-store";
import { usePreferences } from "./preferences";
import { StatusMenu } from "./status-menu";
import { useDark } from "./theme";

const MODIFIER = navigator.platform.startsWith("Mac") ? "⌘" : "Ctrl ";

export function TopBar({
  inWorkspace = true,
  brandAs = "h1",
}: {
  inWorkspace?: boolean;
  brandAs?: "h1" | "span";
}) {
  const dark = useDark();
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const setTheme = usePreferences((state) => state.setTheme);
  const BrandTag = brandAs;

  return (
    <header className="flex h-(--header-h) shrink-0 items-center gap-1.5 border-b bg-card px-2 sm:gap-2.5 sm:px-3">
      <SidebarTrigger className="shrink-0" />
      <div className="flex items-center gap-2">
        <span
          aria-hidden
          className="grid size-6 shrink-0 place-items-center rounded-md bg-primary font-mono text-2xs font-bold tracking-tighter text-primary-foreground"
        >
          TH
        </span>
        {/* Only for a screen reader on a phone, which has no room for it. */}
        <BrandTag className="sr-only text-sm font-semibold tracking-tight whitespace-nowrap lg:not-sr-only">
          Trading harness
        </BrandTag>
      </div>
      {inWorkspace && (
        <>
          <Button
            variant="outline"
            size="sm"
            onClick={openPalette}
            aria-keyshortcuts="Meta+K Control+K"
            className="h-8 justify-start font-normal text-muted-foreground md:w-48 lg:w-56"
          >
            <SearchIcon aria-hidden />
            <span className="sr-only md:not-sr-only">Search or run</span>
            <kbd className="ml-auto hidden rounded bg-muted px-1 py-0.5 font-sans text-2xs text-muted-foreground md:inline">
              {MODIFIER}K
            </kbd>
          </Button>
          <Button
            variant={assistant.isOpen ? "secondary" : "ghost"}
            size="sm"
            // On a phone the room is for Stop trading. The chat panel has a button for the full page there.
            className="hidden h-8 sm:inline-flex"
            aria-pressed={assistant.isOpen}
            onClick={assistant.isOpen ? assistant.close : assistant.open}
          >
            <SparklesIcon aria-hidden />
            <span className="sr-only xl:not-sr-only">Assistant</span>
          </Button>
          <Button
            variant={goals.isOpen ? "secondary" : "ghost"}
            size="sm"
            className="hidden h-8 sm:inline-flex"
            aria-pressed={goals.isOpen}
            onClick={goals.isOpen ? goals.close : goals.open}
          >
            <TargetIcon aria-hidden />
            <span className="sr-only xl:not-sr-only">Goals</span>
          </Button>
        </>
      )}
      <StatusMenu />
      <div className="ml-auto flex min-w-0 items-center gap-1.5 sm:gap-2">
        <TradingControls />
        {inWorkspace && (
          <>
            <Button
              variant="ghost"
              size="sm"
              className="hidden h-8 sm:inline-flex"
              onClick={() => openDialog("customize")}
            >
              <SlidersHorizontalIcon aria-hidden />
              <span className="sr-only min-[1440px]:not-sr-only">Customize</span>
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              className="hidden h-8 w-8 sm:inline-flex"
              onClick={openLayouts}
              aria-label="Layouts"
            >
              <LayoutDashboardIcon aria-hidden />
            </Button>
          </>
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          className="hidden h-8 w-8 sm:inline-flex"
          onClick={() => setTheme(dark ? "light" : "dark")}
          aria-label={dark ? "Use the light theme" : "Use the dark theme"}
        >
          {dark ? <SunIcon aria-hidden /> : <MoonIcon aria-hidden />}
        </Button>
        <SignedInAs compact className="max-w-44 truncate whitespace-nowrap" />
      </div>
    </header>
  );
}
