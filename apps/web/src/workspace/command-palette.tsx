import { useEffect } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useInstruments, useLayouts, useSession } from "@/api/queries";
import { useIsAdmin } from "@/api/roles";
import { TIMEFRAMES } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { INDICATORS, useChartSettings } from "@/features/chart/settings";
import { resetChat, useAssistantView } from "@/features/chat";
import { navigate } from "@/lib/route";
import { exchangeOf, labelOf, tickerOf } from "@/lib/instrument";

import { focusPanel } from "./focus-panel";
import { openLayout } from "./layouts/open-layout";
import { openLayouts } from "./layouts/dialog-store";
import { returnFocus } from "./focus-return";
import { closePalette, openPalette, usePalette } from "./palette-store";
import {
  useIntents,
  usePreferences,
  placeOf,
  type AnyPanel,
  type DrawingKind,
  type OldPanel,
} from "./preferences";

const PANELS: [AnyPanel | OldPanel, string][] = [
  ["chart", "Chart"],
  ["trade", "Trade"],
  ["chat", "Chat"],
  ["watchlist", "Watchlist"],
  ["screener", "Screener"],
  ["movers", "Movers"],
  ["positions", "Positions"],
  ["performance", "Performance"],
  ["orders", "Orders"],
  ["risk", "Limits"],
  ["alerts", "Alerts"],
  ["predictions", "AI view"],
  ["backtests", "Backtests"],
  ["research", "Research"],
  ["news", "News"],
  ["audit", "Activity"],
  ["data", "Data"],
];

const DRAW: [DrawingKind, string][] = [
  ["trend", "Draw a trend line"],
  ["level", "Draw a level"],
  ["range", "Draw a range"],
];

export function CommandPalette({ onSignedOut }: { onSignedOut: () => void }) {
  const open = usePalette((state) => state.open);
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.metaKey || event.ctrlKey)) return;
      event.preventDefault();
      if (usePalette.getState().open) closePalette();
      else openPalette();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      // The sign-in takes over when a session runs out. It must not come back open after that.
      closePalette();
    };
  }, []);
  useEffect(() => (open ? returnFocus : undefined), [open]);

  return (
    <CommandDialog
      open={open}
      onOpenChange={(next) => usePalette.setState({ open: next })}
      title="Search or run"
      description="Find a stock, open a panel or change the chart."
      showCloseButton={false}
    >
      <CommandInput placeholder="Stock, panel or action" />
      <CommandList>
        <CommandEmpty>Nothing matches. Try a symbol, such as TCS.</CommandEmpty>
        <Actions onSignedOut={onSignedOut} />
        <Stocks />
      </CommandList>
    </CommandDialog>
  );
}

function Actions({ onSignedOut }: { onSignedOut: () => void }) {
  const api = useApi();
  const symbol = usePreferences((state) => state.symbol);
  const setTimeframe = usePreferences((state) => state.setTimeframe);
  const setTheme = usePreferences((state) => state.setTheme);
  const watched = usePreferences((state) => state.watchlist.includes(symbol));
  const addToWatchlist = usePreferences((state) => state.addToWatchlist);
  const removeFromWatchlist = usePreferences((state) => state.removeFromWatchlist);
  const { style, indicators, setStyle, setIndicator } = useChartSettings();
  const layouts = useLayouts().data ?? [];
  const { openPanel, openTicket, startDrawing } = useIntents();
  const canSignOut = useSession().data?.required;
  const isAdmin = useIsAdmin();
  const openAssistant = useAssistantView().open;
  const actions: [string, () => void][] = [
    [`Buy ${labelOf(symbol)}`, () => openTicket({ symbol, side: "BUY" })],
    [`Sell ${labelOf(symbol)}`, () => openTicket({ symbol, side: "SELL" })],
    watched
      ? [`Remove ${labelOf(symbol)} from the watchlist`, () => removeFromWatchlist(symbol)]
      : [`Add ${labelOf(symbol)} to the watchlist`, () => addToWatchlist(symbol)],
    ["Open the assistant", openAssistant],
    ...[...PANELS, ...(isAdmin ? [["admin", "Admin"] as const] : [])].map(
      ([id, title]): [string, () => void] => [
        `Open ${title}`,
        () => {
          openPanel(id);
          focusPanel(placeOf(id).panel);
        },
      ],
    ),
    ...DRAW.map(([kind, title]): [string, () => void] => [title, () => startDrawing(kind)]),
    ...TIMEFRAMES.map((timeframe): [string, () => void] => [
      `Chart in ${timeframe} bars`,
      () => setTimeframe(timeframe),
    ]),
    style === "candles"
      ? ["Chart as a line", () => setStyle("line")]
      : ["Chart as candles", () => setStyle("candles")],
    ...INDICATORS.map(({ id, label }): [string, () => void] => [
      `${indicators[id] ? "Hide" : "Show"} ${label} on the chart`,
      () => setIndicator(id, !indicators[id]),
    ]),
    ["Save or manage layouts", openLayouts],
    ...layouts.map((layout): [string, () => void] => [
      `Open the layout ${layout.name}`,
      () => openLayout(layout),
    ]),
    ["Open Account", () => navigate("/account")],
    ["Theme: light", () => setTheme("light")],
    ["Theme: dark", () => setTheme("dark")],
    ["Theme: same as this device", () => setTheme("system")],
  ];
  if (canSignOut) {
    actions.push([
      "Sign out",
      () => {
        api.signOut().then(
          () => {
            resetChat();
            onSignedOut();
          },
          // The session is still open, and hiding that is worse than saying so.
          (error: unknown) => toast.error(errorMessage(error)),
        );
      },
    ]);
  }
  return (
    <CommandGroup heading="Actions">
      {actions.map(([title, run]) => (
        <CommandItem
          key={title}
          onSelect={() => {
            closePalette();
            run();
          }}
        >
          {title}
        </CommandItem>
      ))}
    </CommandGroup>
  );
}

function Stocks() {
  const { data } = useInstruments();
  const setSymbol = usePreferences((state) => state.setSymbol);
  return (
    <CommandGroup heading="Stocks">
      {data?.instruments.map(({ symbol, name }) => (
        <CommandItem
          key={symbol}
          value={`${tickerOf(symbol)} ${exchangeOf(symbol)} ${name}`}
          onSelect={() => {
            closePalette();
            setSymbol(symbol);
          }}
        >
          <SymbolName symbol={symbol} className="w-36 shrink-0 font-medium" />
          <span className="truncate text-muted-foreground">{name}</span>
        </CommandItem>
      ))}
    </CommandGroup>
  );
}
