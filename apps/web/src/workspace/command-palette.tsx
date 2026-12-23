import { useEffect } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useInstruments, useSession } from "@/api/queries";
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
import { resetChat } from "@/features/chat";
import { exchangeOf, labelOf, tickerOf } from "@/lib/instrument";

import { closePalette, usePalette } from "./palette-store";
import { useIntents, usePreferences, type DockTab, type LeftTab } from "./preferences";

const PANELS: [LeftTab | DockTab, string][] = [
  ["watchlist", "Watchlist"],
  ["screener", "Screener"],
  ["positions", "Positions"],
  ["performance", "Performance"],
  ["orders", "Orders"],
  ["risk", "Risk"],
  ["alerts", "Alerts"],
  ["predictions", "Predictions"],
  ["backtests", "Backtests"],
  ["research", "Research"],
  ["news", "News"],
  ["audit", "Audit"],
  ["data", "Data"],
];

export function CommandPalette({ onSignedOut }: { onSignedOut: () => void }) {
  const open = usePalette((state) => state.open);
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.metaKey || event.ctrlKey)) return;
      event.preventDefault();
      usePalette.setState((state) => ({ open: !state.open }));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      // The sign-in takes over when a session runs out. It must not come back open after that.
      closePalette();
    };
  }, []);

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
  const { openPanel, openTicket } = useIntents();
  const canSignOut = useSession().data?.required;
  const isAdmin = useIsAdmin();
  const actions: [string, () => void][] = [
    [`Buy ${labelOf(symbol)}`, () => openTicket({ symbol, side: "BUY" })],
    [`Sell ${labelOf(symbol)}`, () => openTicket({ symbol, side: "SELL" })],
    ...PANELS.map(([id, title]): [string, () => void] => [`Open ${title}`, () => openPanel(id)]),
    ...(isAdmin ? [["Open Admin", () => openPanel("admin")] as [string, () => void]] : []),
    ...TIMEFRAMES.map((timeframe): [string, () => void] => [
      `Chart in ${timeframe} bars`,
      () => setTimeframe(timeframe),
    ]),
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
