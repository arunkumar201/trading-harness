import { defaultFilter } from "cmdk";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useInstruments, useIntegrations, useLayouts, useSession } from "@/api/queries";
import { TIMEFRAMES, type Listing } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import {
  CommandDialog,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { INDICATORS, useChartSettings } from "@/features/chart/settings";
import { resetChat } from "@/features/chat";
import { ListingNotes, NotSynced, useListingSearch } from "@/features/watchlist/listing-search";
import { INTEGRATION_PANELS } from "@/features/integrations/panels";
import { isWorkspacePath, navigate } from "@/lib/route";
import { exchangeOf, labelOf, tickerOf } from "@/lib/instrument";

import { useIsAllowed } from "./allowed";
import { openDialog } from "./dialogs";
import { focusPanel } from "./focus-panel";
import { openLayout } from "./layouts/open-layout";
import { openLayouts } from "./layouts/dialog-store";
import { PRESETS } from "./layouts/presets";
import { returnFocus } from "./focus-return";
import { useNavGroups } from "./nav-items";
import { closePalette, openPalette, usePalette } from "./palette-store";
import { phraseTitle, readPhrase, type Phrase } from "./phrases";
import { useGoTo } from "./use-go-to";
import {
  useIntents,
  usePreferences,
  placeOf,
  watchedIn,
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
  ["leads", "Leads"],
  ["risk", "Limits"],
  ["alerts", "Alerts"],
  ["predictions", "AI view"],
  ["backtests", "Backtests"],
  ["research", "Research"],
  ["news", "News"],
  ["audit", "Activity"],
  ["data", "Data"],
  ...INTEGRATION_PANELS.map(({ tab, title }): [AnyPanel, string] => [tab, title]),
  ["admin", "Admin"],
];

/** The values of the two entries that follow what is typed. */
const PHRASE = "phrase";
const ASK = "ask";
/** A found stock's entry is `stock <place> <symbol>`, and its keywords are all that were found. */
const STOCK = "stock ";
const stockLabel = ({ symbol, name }: Listing) =>
  `${tickerOf(symbol)} ${exchangeOf(symbol)} ${name}`;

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
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (!open) return;
    // The box fades out before it goes. Opened again meanwhile, it is not new, so the dialog doesn't
    // give it the keyboard a second time.
    const frame = requestAnimationFrame(() => input.current?.focus());
    return () => {
      cancelAnimationFrame(frame);
      returnFocus();
    };
  }, [open]);
  const opened = usePalette((state) => state.opened);
  const [search, setSearch] = useState("");
  // Asked for before the box opens. An entry that comes later is not chosen, so Enter would go to the
  // assistant instead of the layout that was typed.
  useLayouts();
  const symbols = useInstruments().data?.instruments;
  const read = useCallback(
    (text: string) => readPhrase(text, symbols?.map(({ symbol }) => symbol) ?? []),
    [symbols],
  );
  const phrase = read(search);
  const found = useListingSearch(search);
  // cmdk keeps what it had marked when rows come later. Home marks the first row again.
  useEffect(() => {
    if (!found.results.length) return;
    const frame = requestAnimationFrame(() =>
      input.current?.dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true })),
    );
    return () => cancelAnimationFrame(frame);
  }, [found.results]);

  return (
    <CommandDialog
      open={open}
      onOpenChange={(next) => usePalette.setState({ open: next })}
      filter={(value, text, keywords) => {
        // A phrase that is understood comes first, and the question for the assistant last.
        if (value === PHRASE) return read(text) ? 2 : 0;
        if (value.startsWith(STOCK)) {
          // The server has ranked them and none may be hidden. All share the best one's score, less
          // a hair by place, so they stay in its order.
          const best = Math.max(
            0.05,
            ...(keywords ?? []).map((label) => defaultFilter(label, text)),
          );
          return best - parseInt(value.slice(STOCK.length), 10) * 1e-6;
        }
        return value === ASK ? 1e-6 : defaultFilter(value, text, keywords);
      }}
      title="Search or run"
      description="Find a stock, open a panel or change the chart."
      showCloseButton={false}
    >
      <Search key={opened} input={input} onChange={setSearch} />
      <CommandList>
        {search.trim() && <PhraseItem phrase={phrase} />}
        <Actions onSignedOut={onSignedOut} />
        <Stocks found={found} />
        {/* Not while stocks are looked up, or an early Enter would ask the assistant for one. */}
        {search.trim() && !found.waiting && <AskItem text={search.trim()} />}
      </CommandList>
    </CommandDialog>
  );
}

/** The workspace, for what only it can show. On it, the view stays. */
function useToDesk(): () => void {
  return () => {
    if (!isWorkspacePath(window.location.pathname)) navigate("/workspace");
  };
}

/** What was typed, passed on for the phrases. It starts empty each time the box opens. */
function Search({
  input,
  onChange,
}: {
  input: RefObject<HTMLInputElement | null>;
  onChange: (text: string) => void;
}) {
  const [text, setText] = useState("");
  const ticker = tickerOf(usePreferences((state) => state.symbol));
  useEffect(() => () => onChange(""), [onChange]);
  return (
    <CommandInput
      ref={input}
      placeholder={`Stock, panel or action, or buy ${ticker} 10`}
      value={text}
      onValueChange={(next) => {
        setText(next);
        onChange(next);
      }}
    />
  );
}

/** Opens a filled-in form. It sends nothing. */
function PhraseItem({ phrase }: { phrase: Phrase | null }) {
  const { openTicket, openAlert, openPanel } = useIntents();
  const toDesk = useToDesk();
  const run = () => {
    if (!phrase) return;
    closePalette();
    toDesk();
    if (phrase.kind === "ticket") {
      const { symbol, side, quantity, price } = phrase;
      openTicket({ symbol, side, quantity, price });
    } else if (phrase.kind === "alert") {
      openAlert({ symbol: phrase.symbol, side: phrase.side, level: phrase.level });
      focusPanel("alerts");
    } else {
      const panel = phrase.kind === "research" ? "research" : "predictions";
      usePreferences.setState({ symbol: phrase.symbol });
      openPanel(panel);
      focusPanel(panel);
    }
  };
  return (
    <CommandGroup heading="Fill in">
      <CommandItem value={PHRASE} onSelect={run}>
        {phrase && phraseTitle(phrase)}
      </CommandItem>
    </CommandGroup>
  );
}

/** Puts the words in the chat box. The person still presses send. */
function AskItem({ text }: { text: string }) {
  const askInChat = useIntents((state) => state.askInChat);
  const toDesk = useToDesk();
  return (
    <CommandGroup heading="Assistant">
      <CommandItem
        value={ASK}
        onSelect={() => {
          closePalette();
          toDesk();
          askInChat(text);
        }}
      >
        <span className="truncate">Ask the assistant: {text}</span>
      </CommandItem>
    </CommandGroup>
  );
}

function Actions({ onSignedOut }: { onSignedOut: () => void }) {
  const api = useApi();
  const symbol = usePreferences((state) => state.symbol);
  const setTimeframe = usePreferences((state) => state.setTimeframe);
  const setTheme = usePreferences((state) => state.setTheme);
  const setDensity = usePreferences((state) => state.setDensity);
  const watched = usePreferences((state) => watchedIn(state).includes(symbol));
  const addToWatchlist = usePreferences((state) => state.addToWatchlist);
  const removeFromWatchlist = usePreferences((state) => state.removeFromWatchlist);
  const { style, indicators, setStyle, setIndicator } = useChartSettings();
  const layouts = useLayouts().data ?? [];
  const { openPanel, openTicket, startDrawing } = useIntents();
  const integrations = useIntegrations().data;
  const canSignOut = useSession().data?.required;
  const isAllowed = useIsAllowed();
  const isOn = (panel: AnyPanel | OldPanel) => {
    const own = INTEGRATION_PANELS.find(({ tab }) => tab === panel);
    return !own || integrations?.some((item) => item.id === own.id && item.on) === true;
  };
  const goTo = useGoTo();
  const toDesk = useToDesk();
  const places = useNavGroups().flatMap(({ items }) => items);
  // The sidebar may call a panel something else, and that finds it too.
  const sidebarName = (id: string) => places.find((item) => item.id === id)?.label;
  const desk = (run: () => void) => () => {
    toDesk();
    run();
  };
  const actions: [string, () => void, string?][] = [
    [`Buy ${labelOf(symbol)}`, desk(() => openTicket({ symbol, side: "BUY" }))],
    [`Sell ${labelOf(symbol)}`, desk(() => openTicket({ symbol, side: "SELL" }))],
    watched
      ? [`Remove ${labelOf(symbol)} from the watchlist`, () => removeFromWatchlist(symbol)]
      : [`Add ${labelOf(symbol)} to the watchlist`, () => addToWatchlist(symbol)],
    ["Open the assistant", () => goTo({ view: "assistant" })],
    ["Open Goals", () => goTo({ view: "goals" })],
    ["Open Trading Desk", () => goTo({ view: "desk" })],
    ...PANELS.filter(([id]) => isAllowed(id) && isOn(id)).map(
      ([id, title]): [string, () => void, string?] => [
        `Open ${title}`,
        // The store knows the old names of views, which the address doesn't.
        id === "risk" || id === "performance"
          ? desk(() => {
              openPanel(id);
              focusPanel(placeOf(id).panel);
            })
          : () => goTo({ panel: id }),
        sidebarName(id),
      ],
    ),
    ...DRAW.map(([kind, title]): [string, () => void] => [title, desk(() => startDrawing(kind))]),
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
    ["Customize the workspace", () => openDialog("customize")],
    ["Keyboard shortcuts", () => openDialog("shortcuts")],
    ...PRESETS.map(({ layout }): [string, () => void] => [
      `Start from the ${layout.name} layout`,
      desk(() => openLayout(layout)),
    ]),
    ["Save or manage layouts", openLayouts],
    ...layouts.map((layout): [string, () => void] => [
      `Open the layout ${layout.name}`,
      desk(() => openLayout(layout)),
    ]),
    ...places.flatMap(({ label, place }): [string, () => void][] =>
      "to" in place ? [[`Open ${label}`, () => navigate(place.to)]] : [],
    ),
    ["Open Risk notice", () => navigate("/legal/risk")],
    ["Density: compact", () => setDensity("compact")],
    ["Density: comfortable", () => setDensity("comfortable")],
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
      {actions.map(([title, run, also]) => (
        <CommandItem
          key={title}
          keywords={also ? [also] : undefined}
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

function Stocks({ found }: { found: ReturnType<typeof useListingSearch> }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const toDesk = useToDesk();
  const labels = found.results.map(stockLabel);
  if (found.failed || found.notSynced) {
    return (
      <div role="status" className="px-4 py-2 text-sm text-muted-foreground">
        {found.failed ? "The symbol list didn't load." : <NotSynced />}
      </div>
    );
  }
  if (!found.results.length) return null;
  return (
    <CommandGroup heading="Stocks">
      {found.results.map((listing, at) => (
        <CommandItem
          key={listing.symbol}
          value={`${STOCK}${at} ${listing.symbol}`}
          keywords={labels}
          onSelect={() => {
            closePalette();
            toDesk();
            setSymbol(listing.symbol);
          }}
        >
          <SymbolName symbol={listing.symbol} className="w-36 shrink-0 font-medium" />
          <span className="min-w-0 flex-1 truncate text-muted-foreground">{listing.name}</span>
          <ListingNotes listing={listing} synthetic={found.synthetic} />
        </CommandItem>
      ))}
    </CommandGroup>
  );
}
