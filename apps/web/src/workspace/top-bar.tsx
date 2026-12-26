import {
  EllipsisVerticalIcon,
  LayoutDashboardIcon,
  MoonIcon,
  SearchIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SunIcon,
  TargetIcon,
  type LucideIcon,
} from "lucide-react";
import { useRef } from "react";

import { useMarkets } from "@/api/queries";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { SignedInAs } from "@/features/session/signed-in-as";
import { TradingControls } from "@/features/trading";

import { openDialog } from "./dialogs";
import { openLayouts } from "./layouts/dialog-store";
import { MarketItems, MarketPicker } from "./market-picker";
import { openPalette } from "./palette-store";
import { usePreferences } from "./preferences";
import { StatusMenu } from "./status-menu";
import { useDark } from "./theme";
import { useGoTo } from "./use-go-to";

const MODIFIER = navigator.platform.startsWith("Mac") ? "⌘" : "Ctrl ";

export function TopBar({
  brandAs = "h1",
  accountBelow = false,
}: {
  brandAs?: "h1" | "span";
  /** The account strip is under this bar, and says itself when everything is a sample. */
  accountBelow?: boolean;
}) {
  const dark = useDark();
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const goTo = useGoTo();
  const setTheme = usePreferences((state) => state.setTheme);
  const BrandTag = brandAs;

  return (
    <header className="flex h-(--header-h) shrink-0 items-center gap-1 border-b bg-card px-1.5 sm:gap-1.5 sm:px-3 xl:gap-2.5">
      <SidebarTrigger className="shrink-0" />
      <div className="flex items-center gap-2 max-sm:contents">
        <span
          aria-hidden
          // From this width the sidebar has the brand.
          className="grid size-6 shrink-0 place-items-center rounded-md bg-primary font-mono text-2xs font-bold tracking-tighter text-primary-foreground max-sm:hidden lg:hidden"
        >
          TH
        </span>
        {/* The sidebar shows the name. Here it names the page for a screen reader. */}
        <BrandTag className="sr-only">Trading harness</BrandTag>
      </div>
      <Button
        variant="outline"
        size="sm"
        onClick={openPalette}
        aria-keyshortcuts="Meta+K Control+K"
        className="h-8 justify-start font-normal text-muted-foreground max-sm:px-2 lg:w-36 xl:w-56"
      >
        <SearchIcon aria-hidden />
        <span className="sr-only lg:not-sr-only">Search or run</span>
        <kbd className="ml-auto hidden rounded bg-muted px-1 py-0.5 font-sans text-2xs text-muted-foreground lg:inline">
          {MODIFIER}K
        </kbd>
      </Button>
      <Button
        variant={assistant.isOpen ? "secondary" : "ghost"}
        size="sm"
        // On a phone the room is for Stop trading. The chat panel has a button for the full page there.
        className="hidden h-8 sm:inline-flex"
        aria-pressed={assistant.isOpen}
        onClick={assistant.isOpen ? assistant.close : () => goTo({ view: "assistant" })}
      >
        <SparklesIcon aria-hidden />
        <span className="sr-only xl:not-sr-only">Assistant</span>
      </Button>
      <Button
        variant={goals.isOpen ? "secondary" : "ghost"}
        size="sm"
        className="hidden h-8 sm:inline-flex"
        aria-pressed={goals.isOpen}
        onClick={goals.isOpen ? goals.close : () => goTo({ view: "goals" })}
      >
        <TargetIcon aria-hidden />
        <span className="sr-only xl:not-sr-only">Goals</span>
      </Button>
      <Divider />
      <MarketPicker />
      <StatusMenu accountBelow={accountBelow} />
      <div className="ml-auto flex min-w-0 items-center gap-1 sm:gap-1.5">
        <Divider />
        <TradingControls />
        <IconAction
          label="Customize"
          icon={SlidersHorizontalIcon}
          onClick={() => openDialog("customize")}
        />
        <IconAction label="Layouts" icon={LayoutDashboardIcon} onClick={openLayouts} />
        <IconAction
          label={dark ? "Use the light theme" : "Use the dark theme"}
          icon={dark ? SunIcon : MoonIcon}
          onClick={() => setTheme(dark ? "light" : "dark")}
        />
        <MoreActions dark={dark} />
        <SignedInAs compact className="shrink-0 whitespace-nowrap max-sm:px-0.5" />
      </div>
    </header>
  );
}

/** On a phone, what the bar has no room for. */
function MoreActions({ dark }: { dark: boolean }) {
  const goTo = useGoTo();
  const setTheme = usePreferences((state) => state.setTheme);
  const hasMarkets = useMarkets().length > 0;
  const trigger = useRef<HTMLButtonElement>(null);
  const chosen = useRef<(() => void) | null>(null);
  const actions: [string, LucideIcon, () => void][] = [
    ["Assistant", SparklesIcon, () => goTo({ view: "assistant" })],
    ["Goals", TargetIcon, () => goTo({ view: "goals" })],
    ["Customize", SlidersHorizontalIcon, () => openDialog("customize")],
    ["Layouts", LayoutDashboardIcon, openLayouts],
    [
      dark ? "Use the light theme" : "Use the dark theme",
      dark ? SunIcon : MoonIcon,
      () => setTheme(dark ? "light" : "dark"),
    ],
  ];
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          ref={trigger}
          variant="ghost"
          size="icon-sm"
          className="sm:hidden"
          aria-label="More actions"
        >
          <EllipsisVerticalIcon aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        // Run once the menu is gone, so that a dialog gives the keyboard back to this button.
        onCloseAutoFocus={(event) => {
          if (!chosen.current) return;
          event.preventDefault();
          trigger.current?.focus();
          chosen.current();
          chosen.current = null;
        }}
      >
        <MarketItems />
        {hasMarkets && <DropdownMenuSeparator />}
        {actions.map(([label, Icon, run]) => (
          <DropdownMenuItem key={label} onSelect={() => (chosen.current = run)}>
            <Icon aria-hidden /> {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Between the three groups of the bar. A phone has no room to spend on it. */
function Divider() {
  return <span aria-hidden className="hidden h-5 w-px shrink-0 bg-border sm:block" />;
}

/** A tool of the bar: an icon, with its name in a tooltip and for a screen reader. */
function IconAction({
  label,
  icon: Icon,
  onClick,
}: {
  label: string;
  icon: LucideIcon;
  onClick: () => void;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          className="hidden sm:inline-flex"
          aria-label={label}
          onClick={onClick}
        >
          <Icon aria-hidden />
        </Button>
      </TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}
