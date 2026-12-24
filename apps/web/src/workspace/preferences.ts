import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, keptForPerson, personalKey } from "@/lib/belongings";

import type { Side, Timeframe } from "@/api/types";
import { INTEGRATION_TABS, type IntegrationTab } from "@/features/integrations/panels";
import type { PortfolioView } from "@/features/trading/url-params";

import {
  DEFAULT_ARRANGEMENT,
  readArrangement,
  showSection,
  type Arrangement,
  type SectionId,
} from "./sections";

export type Theme = "system" | "dark" | "light";
/** `auto` is compact with a mouse and comfortable for a finger. */
export type Density = "auto" | "compact" | "comfortable";
export const LEFT_TABS = ["watchlist", "screener"] as const;
export type LeftTab = (typeof LEFT_TABS)[number];
const OWN_DOCK_TABS = [
  "positions",
  "orders",
  "news",
  "research",
  "backtests",
  "alerts",
  "audit",
  "data",
  "admin",
] as const;
export type DockTab = (typeof OWN_DOCK_TABS)[number] | IntegrationTab;
/** Those of the app, then one for each integration that has a screen. */
export const DOCK_TABS: readonly DockTab[] = [...OWN_DOCK_TABS, ...INTEGRATION_TABS];
/** The tabs for every day. The rest stand under More until someone pins them. */
export const PINNED_TABS: readonly DockTab[] = DOCK_TABS.slice(0, 6);
export const RIGHT_TABS = ["predictions", "chat"] as const;
export type RightTab = (typeof RIGHT_TABS)[number];
/** Sections of their own in a wide window. A phone shows them one at a time, like the rest. */
export const FIXED_PANELS = ["chart", "trade", "movers"] as const;
export type FixedPanel = (typeof FIXED_PANELS)[number];
export type AnyPanel = LeftTab | DockTab | RightTab | FixedPanel;

/** Panels that became views of Positions. Old links and layouts still name them. */
export const OLD_PANELS = ["performance", "risk"] as const;
export type OldPanel = (typeof OLD_PANELS)[number];
const VIEW_OF_OLD: Record<OldPanel, PortfolioView> = { performance: "performance", risk: "limits" };

const isOneOf = <Id extends string>(ids: readonly Id[], id: string): id is Id =>
  ids.some((item) => item === id);

/** What to open for a name from a link, a layout or a command. */
export const placeOf = (
  id: AnyPanel | OldPanel,
): { panel: AnyPanel; portfolio: PortfolioView | null } =>
  isOneOf(OLD_PANELS, id)
    ? { panel: "positions", portfolio: VIEW_OF_OLD[id] }
    : { panel: id, portfolio: null };

export type DrawingKind = "trend" | "level" | "range";

interface Preferences {
  theme: Theme;
  density: Density;
  /** Whether keys such as B and ? work without Ctrl. */
  singleKeys: boolean;
  symbol: string;
  timeframe: Timeframe;
  watchlist: string[];
  /** The list that the account had last, and whose account. See `use-watchlist-sync.ts`. */
  watchlistSaved: { owner: string; symbols: string[] } | null;
  leftTab: LeftTab;
  dockTab: DockTab;
  rightTab: RightTab;
  /** The tabs of the dock, in order. The rest stand under More. */
  dockPinned: DockTab[];
  /** The sections of a wide window: which show, where and in which order. */
  sections: Arrangement;
  setTheme: (theme: Theme) => void;
  setDensity: (density: Density) => void;
  setSingleKeys: (on: boolean) => void;
  setSymbol: (symbol: string) => void;
  setTimeframe: (timeframe: Timeframe) => void;
  setLeftTab: (tab: LeftTab) => void;
  setDockTab: (tab: DockTab) => void;
  setRightTab: (tab: RightTab) => void;
  setDockPinned: (tabs: DockTab[]) => void;
  /** Changes the arrangement with one of the functions of `sections.ts`. */
  arrange: (change: (sections: Arrangement) => Arrangement) => void;
  addToWatchlist: (symbol: string) => void;
  removeFromWatchlist: (symbol: string) => void;
  moveInWatchlist: (symbol: string, by: -1 | 1) => void;
  /** Moves off stocks this market doesn't have. A list with some known stocks is left alone. */
  fitToMarket: (symbols: readonly string[]) => void;
}

const STARTING_STOCKS = 8;
const FIRST_WATCHLIST = ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "ITC", "LT"];

/** What someone who never chose a stock watches in this market. */
export const startingWatchlist = (symbols: readonly string[]): string[] =>
  FIRST_WATCHLIST.some((item) => symbols.includes(item))
    ? [...FIRST_WATCHLIST]
    : symbols.slice(0, STARTING_STOCKS);

/**
 * What the person set up, kept in this browser. Never put prices, orders or secrets in here. The
 * address of the page holds the stock, the interval and the tabs too, and wins: see `use-url-sync.ts`.
 */
export const usePreferences = create<Preferences>()(
  persist(
    (set) => ({
      theme: "dark",
      density: "auto",
      singleKeys: true,
      symbol: "RELIANCE",
      timeframe: "1d",
      watchlist: [...FIRST_WATCHLIST],
      watchlistSaved: null,
      leftTab: "watchlist",
      dockTab: "positions",
      rightTab: "predictions",
      dockPinned: [...PINNED_TABS],
      sections: DEFAULT_ARRANGEMENT,
      setTheme: (theme) => set({ theme }),
      setDensity: (density) => set({ density }),
      setSingleKeys: (singleKeys) => set({ singleKeys }),
      setSymbol: (symbol) => {
        set({ symbol });
        useIntents.setState({ panel: { id: "chart" } });
      },
      setTimeframe: (timeframe) => set({ timeframe }),
      setLeftTab: (leftTab) => set({ leftTab }),
      setDockTab: (dockTab) => set({ dockTab }),
      setRightTab: (rightTab) => set({ rightTab }),
      setDockPinned: (dockPinned) => set({ dockPinned }),
      arrange: (change) => set(({ sections }) => ({ sections: change(sections) })),
      addToWatchlist: (symbol) =>
        set(({ watchlist }) =>
          watchlist.includes(symbol) ? {} : { watchlist: [...watchlist, symbol] },
        ),
      removeFromWatchlist: (symbol) =>
        set(({ watchlist }) => ({ watchlist: watchlist.filter((item) => item !== symbol) })),
      moveInWatchlist: (symbol, by) =>
        set(({ watchlist }) => {
          const from = watchlist.indexOf(symbol);
          const other = watchlist[from + by];
          if (from < 0 || other === undefined) return {};
          const next = [...watchlist];
          next[from] = other;
          next[from + by] = symbol;
          return { watchlist: next };
        }),
      fitToMarket: (symbols) =>
        set(({ symbol, watchlist }) => {
          const known = new Set(symbols);
          if (!known.size) return {};
          const kept =
            !watchlist.length || watchlist.some((item) => known.has(item))
              ? watchlist
              : startingWatchlist(symbols);
          const first = kept.find((item) => known.has(item)) ?? symbols[0] ?? symbol;
          return { watchlist: kept, symbol: known.has(symbol) ? symbol : first };
        }),
    }),
    {
      name: "harness.preferences",
      storage: keptForPerson(),
      version: 1,
      merge: (kept, now) => {
        const known = kept as Partial<Preferences> | undefined;
        // Another version may have kept sections that this one doesn't have.
        return {
          ...now,
          ...known,
          sections: readArrangement(known?.sections) ?? DEFAULT_ARRANGEMENT,
        };
      },
    },
  ),
);
belongsToPerson(usePreferences);

/**
 * Takes over the watchlist when another tab changes it. Without this, the next change here would undo
 * that one. Each tab keeps its own symbol and panels. Returns how to stop.
 */
export function followOtherTabs(): () => void {
  window.addEventListener("storage", takeWatchlist);
  return () => window.removeEventListener("storage", takeWatchlist);
}

function takeWatchlist({ key, newValue }: StorageEvent): void {
  if (key !== personalKey("harness.preferences") || !newValue) return;
  const { watchlist, watchlistSaved = null } =
    (JSON.parse(newValue) as { state?: Partial<Preferences> }).state ?? {};
  if (!watchlist) return;
  // Setting an equal list would answer the other tab, which would answer this one, and so on.
  const now = usePreferences.getState();
  const isSame =
    watchlist.join() === now.watchlist.join() &&
    JSON.stringify(watchlistSaved) === JSON.stringify(now.watchlistSaved);
  if (!isSame) usePreferences.setState({ watchlist, watchlistSaved });
}

/** Which tab setting shows a panel. Empty for a panel that has no tab in a wide window. */
export const tabFor = (
  id: AnyPanel,
): Partial<Pick<Preferences, "leftTab" | "dockTab" | "rightTab">> => {
  if (isOneOf(LEFT_TABS, id)) return { leftTab: id };
  if (isOneOf(RIGHT_TABS, id)) return { rightTab: id };
  return isOneOf(DOCK_TABS, id) ? { dockTab: id } : {};
};

/** The section of a wide window that holds a panel. */
export const sectionOf = (id: AnyPanel): SectionId => {
  if (isOneOf(LEFT_TABS, id)) return "markets";
  if (isOneOf(RIGHT_TABS, id)) return "ai";
  return isOneOf(DOCK_TABS, id) ? "dock" : id;
};

/** Opens the tab of a panel. Brings its section back too if it was hidden: someone asked for it. */
const reveal = (id: AnyPanel): void => {
  usePreferences.setState(({ sections }) => ({
    ...tabFor(id),
    sections: showSection(sections, sectionOf(id)),
  }));
};

/** Requests from one panel to another. Not kept after a reload. */
interface Intents {
  /** Fills in the order ticket. `id` changes every time, so the same request twice still counts. */
  ticket: { id: number; symbol: string; side: Side; quantity?: number; price?: number } | null;
  /** Puts a question in the chat box. The person still presses send. */
  chatDraft: { id: number; text: string } | null;
  /** The backtest the results panel should open. */
  backtestId: string | null;
  /** The research run the research panel should open. */
  researchId: string | null;
  /** The panel to bring to the front. A new object each time, so asking twice still counts. */
  panel: { id: AnyPanel } | null;
  /** Fills in the form for a new alert. The person still presses Add. */
  alertDraft: { id: number; symbol: string; side: "above" | "below"; level: number } | null;
  /** The view of Positions to open. It lives in the address, so `use-url-sync.ts` puts it there. */
  portfolio: { view: PortfolioView } | null;
  /** The screen of the Integrations panel to open. Its place is in the address too. */
  integration: { id: string } | null;
  /** The drawing tool in hand. The next press on the chart places a point with it. */
  drawTool: DrawingKind | null;
  openPanel: (id: AnyPanel | OldPanel) => void;
  startDrawing: (kind: DrawingKind) => void;
  openTicket: (ticket: { symbol: string; side: Side; quantity?: number; price?: number }) => void;
  askInChat: (text: string) => void;
  openAlert: (alert: { symbol: string; side: "above" | "below"; level: number }) => void;
  openBacktest: (id: string) => void;
  openResearch: (id: string) => void;
  openIntegration: (id: string) => void;
}

let nextId = 1;

export const useIntents = create<Intents>()((set) => ({
  ticket: null,
  chatDraft: null,
  backtestId: null,
  researchId: null,
  panel: null,
  alertDraft: null,
  portfolio: null,
  integration: null,
  drawTool: null,
  openPanel: (asked) => {
    const { panel: id, portfolio: view } = placeOf(asked);
    set({ panel: { id }, ...(view && { portfolio: { view } }) });
    reveal(id);
  },
  startDrawing: (drawTool) => {
    set({ drawTool, panel: { id: "chart" } });
    reveal("chart");
  },
  openTicket: (ticket) => {
    set({ ticket: { id: nextId++, ...ticket } });
    usePreferences.setState({ symbol: ticket.symbol });
    reveal("trade");
  },
  askInChat: (text) => {
    set({ chatDraft: { id: nextId++, text } });
    reveal("chat");
  },
  openAlert: (alert) => {
    set({ alertDraft: { id: nextId++, ...alert }, panel: { id: "alerts" } });
    usePreferences.setState({ symbol: alert.symbol });
    reveal("alerts");
  },
  openBacktest: (backtestId) => {
    set({ backtestId, panel: { id: "backtests" } });
    reveal("backtests");
  },
  openResearch: (researchId) => {
    set({ researchId, panel: { id: "research" } });
    reveal("research");
  },
  openIntegration: (id) => {
    set({ integration: { id }, panel: { id: "integrations" } });
    reveal("integrations");
  },
}));
