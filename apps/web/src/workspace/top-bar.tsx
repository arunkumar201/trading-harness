import { LayoutDashboardIcon, MoonIcon, SearchIcon, SunIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { SignedInAs } from "@/features/session/signed-in-as";
import { AccountStrip } from "@/features/trading";

import { openLayouts } from "./layouts/dialog-store";
import { openPalette } from "./palette-store";
import { usePreferences } from "./preferences";
import { StatusMenu } from "./status-menu";
import { useDark } from "./theme";

const MODIFIER = navigator.platform.startsWith("Mac") ? "⌘" : "Ctrl ";

export function TopBar() {
  const dark = useDark();
  const setTheme = usePreferences((state) => state.setTheme);
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-card px-2 sm:gap-3 sm:px-3">
      <h1 className="hidden font-semibold whitespace-nowrap lg:block">Trading harness</h1>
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
      <StatusMenu />
      <SignedInAs className="hidden max-w-40 truncate whitespace-nowrap sm:block" />
      <div className="ml-auto min-w-0">
        <AccountStrip />
      </div>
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
