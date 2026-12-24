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

export function TopBar() {
  const dark = useDark();
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const setTheme = usePreferences((state) => state.setTheme);
  return (
    <header className="flex h-10 shrink-0 items-center gap-2 border-b bg-card px-2 sm:gap-3 sm:px-3">
      {/* Only for a screen reader on a phone, which has no room for it. */}
      <h1 className="sr-only font-semibold whitespace-nowrap lg:not-sr-only">Trading harness</h1>
      <Button
        variant="outline"
        size="sm"
        onClick={openPalette}
        aria-keyshortcuts="Meta+K Control+K"
        className="justify-start font-normal text-muted-foreground md:w-52"
      >
        <SearchIcon aria-hidden />
        <span className="sr-only md:not-sr-only">Search or run</span>
        <kbd className="ml-auto hidden font-sans text-2xs md:inline">{MODIFIER}K</kbd>
      </Button>
      <Button
        variant={assistant.isOpen ? "secondary" : "ghost"}
        size="sm"
        // On a phone the room is for Stop trading. The chat panel has a button for the full page there.
        className="hidden sm:inline-flex"
        aria-pressed={assistant.isOpen}
        onClick={assistant.isOpen ? assistant.close : assistant.open}
      >
        <SparklesIcon aria-hidden />
        <span className="sr-only xl:not-sr-only">Assistant</span>
      </Button>
      <Button
        variant={goals.isOpen ? "secondary" : "ghost"}
        size="sm"
        className="hidden sm:inline-flex"
        aria-pressed={goals.isOpen}
        onClick={goals.isOpen ? goals.close : goals.open}
      >
        <TargetIcon aria-hidden />
        <span className="sr-only xl:not-sr-only">Goals</span>
      </Button>
      <StatusMenu />
      <SignedInAs compact className="max-w-40 truncate whitespace-nowrap" />
      <div className="ml-auto min-w-0">
        <TradingControls />
      </div>
      <Button
        variant="ghost"
        size="sm"
        className="hidden sm:inline-flex"
        onClick={() => openDialog("customize")}
      >
        <SlidersHorizontalIcon aria-hidden />
        <span className="sr-only min-[1440px]:not-sr-only">Customize</span>
      </Button>
      <Button
        variant="ghost"
        size="icon-sm"
        className="hidden sm:inline-flex"
        onClick={openLayouts}
        aria-label="Layouts"
      >
        <LayoutDashboardIcon aria-hidden />
      </Button>
      <Button
        variant="ghost"
        size="icon-sm"
        className="hidden sm:inline-flex"
        onClick={() => setTheme(dark ? "light" : "dark")}
        aria-label={dark ? "Use the light theme" : "Use the dark theme"}
      >
        {dark ? <SunIcon aria-hidden /> : <MoonIcon aria-hidden />}
      </Button>
    </header>
  );
}
