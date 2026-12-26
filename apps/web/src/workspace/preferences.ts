import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, keptForPerson, personalKey } from "@/lib/belongings";

import { sameName } from "@/api/layout";
import type {
  BacktestTrade,
  DisplayChoice,
  OrderType,
  SavedScreen,
  Side,
  Timeframe,
} from "@/api/types";
import { countryOf, type Country } from "@/lib/instrument";
import { INTEGRATION_TABS, type IntegrationTab } from "@/features/integrations/panels";
import type { PortfolioView } from "@/features/trading/url-params";

import {
  DEFAULT_ARRANGEMENT,
  readArrangement,
  showSection,
  type Arrangement,
  type SectionId,
} from "./sections";
import type { NavGroupId } from "./nav-items";
import { MOST_LISTED, NO_SETTINGS, type SharedSettings } from "./shared-settings";

export type Theme = "system" | "dark" | "light";
/** `auto` is compact with a mouse and comfortable for a finger. */
export type Density = "auto" | "compact" | "comfortable";
export const LEFT_TABS = ["watchlist", "screener"] as const;
export type LeftTab = (typeof LEFT_TABS)[number];
const OWN_DOCK_TABS = [
  "positions",
  "orders",
  "leads",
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
export const PINNED_TABS: readonly DockTab[] = DOCK_TABS.slice(0, 7);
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

interface Preferences extends SharedSettings {
  theme: Theme;
  density: Density;
  /** Whether keys such as B and ? work without Ctrl. */
  singleKeys: boolean;
  symbol: string;
  timeframe: Timeframe;
  /** The sidebar groups that the person opened or closed. */
  navOpen: Partial<Record<NavGroupId, boolean>>;
  /** The sidebar items that the person hid. The search box still finds them. */
  navHidden: string[];
  setNavOpen: (group: NavGroupId, open: boolean) => void;
  setNavHidden: (item: string, hidden: boolean) => void;
  showAllNav: () => void;
  watchlist: string[];
  /** The list that the account had last, and whose account. See `use-watchlist-sync.ts`. */
  watchlistSaved: { owner: string; symbols: string[] } | null;
  /** The name of the watchlist that shows. Empty for the first one, which has no name. */
  openList: string;
  /** The settings that the account had last. See `use-workspace-sync.ts`. */
  settingsSaved: SharedSettings | null;
  leftTab: LeftTab;
  dockTab: DockTab;
  rightTab: RightTab;
  /** The tabs of the dock, in order. The rest stand under More. */
  dockPinned: DockTab[];
  /** The sections of a wide window: which show, where and in which order. */
  sections: Arrangement;
  /** How large the sections are, as this person last dragged them. Empty for the usual sizes. */
  sizes: Record<string, Record<string, number>>;
  /** Whether the person arranged something that the account doesn't have yet. */
  isArranged: boolean;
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
  setSize: (group: string, sizes: Record<string, number>) => void;
  setOpenList: (name: string) => void;
  /** Adds an empty watchlist and opens it. */
  addList: (name: string) => void;
  renameList: (from: string, to: string) => void;
  removeList: (name: string) => void;
  /** Replaces the screen of the same name. */
  saveScreen: (screen: SavedScreen) => void;
  removeScreen: (name: string) => void;
  /** The columns of a table. Null shows as many as fit. */
  setColumns: (table: string, columns: string[] | null) => void;
  /** How to show times and numbers. A null goes back to the company's value. */
  setDisplay: (choice: Partial<DisplayChoice>) => void;
  /** These three change the watchlist that shows. */
  addToWatchlist: (symbol: string) => void;
  removeFromWatchlist: (symbol: string) => void;
  moveInWatchlist: (symbol: string, by: -1 | 1) => void;
  /**
   * Moves off stocks this market doesn't have. A list with some known stocks is left alone.
   * `listed` are shares without a price: they can be chosen, and are never put in a list.
   */
  fitToMarket: (priced: readonly string[], listed?: readonly string[]) => void;
  /** Takes made-up demo companies off every list. An emptied list gets the real starting one. */
  dropInvented: (invented: readonly string[]) => void;
}

/** The stocks of the watchlist that shows. */
export const watchedIn = ({
  watchlist,
  watchlists,
  openList,
}: Pick<Preferences, "watchlist" | "watchlists" | "openList">): string[] =>
  watchlists.find(({ name }) => name === openList)?.symbols ?? watchlist;

/** What to show of a market: the first of its shares on the watchlist, or of all with a price. */
export const shareOf = (country: Country, priced: readonly string[]): string | undefined => {
  const there = priced.filter((symbol) => countryOf(symbol) === country);
  return watchedIn(usePreferences.getState()).find((symbol) => there.includes(symbol)) ?? there[0];
};

/** The same change for the first watchlist and for a named one. */
export const changeWatched =
  (change: (symbols: string[]) => string[], list?: string) =>
  (state: Preferences): Partial<Preferences> => {
    const name = list ?? state.openList;
    if (!state.watchlists.some((item) => item.name === name)) {
      return { watchlist: change(state.watchlist) };
    }
    return {
      watchlists: state.watchlists.map((item) =>
        item.name === name
          ? { ...item, symbols: change(item.symbols).slice(0, MOST_LISTED) }
          : item,
      ),
    };
  };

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
      navOpen: {},
      navHidden: [],
      setNavOpen: (group, open) =>
        set(({ navOpen }) => ({ navOpen: { ...navOpen, [group]: open } })),
      setNavHidden: (item, hidden) =>
        set(({ navHidden }) => ({
          navHidden: [...navHidden.filter((id) => id !== item), ...(hidden ? [item] : [])],
        })),
      showAllNav: () => set({ navHidden: [] }),
      watchlist: [...FIRST_WATCHLIST],
      watchlistSaved: null,
      ...NO_SETTINGS,
      openList: "",
      settingsSaved: null,
      leftTab: "watchlist",
      dockTab: "positions",
      rightTab: "predictions",
      dockPinned: [...PINNED_TABS],
      sections: DEFAULT_ARRANGEMENT,
      sizes: {},
      isArranged: false,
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
      setDockPinned: (dockPinned) => set({ dockPinned, isArranged: true }),
      arrange: (change) =>
        set(({ sections }) => ({ sections: change(sections), isArranged: true })),
      setSize: (group, now) =>
        set(({ sizes }) => ({ sizes: { ...sizes, [group]: now }, isArranged: true })),
      setOpenList: (openList) => set({ openList }),
      addList: (name) =>
        set(({ watchlists }) => ({
          watchlists: [...watchlists, { name, symbols: [] }],
          openList: name,
        })),
      renameList: (from, to) =>
        set(({ watchlists, openList }) => ({
          watchlists: watchlists.map((item) => (item.name === from ? { ...item, name: to } : item)),
          openList: openList === from ? to : openList,
        })),
      removeList: (name) =>
        set(({ watchlists, openList }) => ({
          watchlists: watchlists.filter((item) => item.name !== name),
          openList: openList === name ? "" : openList,
        })),
      saveScreen: (screen) =>
        set(({ screens }) => ({
          screens: [...screens.filter(({ name }) => !sameName(name, screen.name)), screen],
        })),
      removeScreen: (name) =>
        set(({ screens }) => ({ screens: screens.filter((item) => item.name !== name) })),
      setColumns: (table, ids) =>
        set(({ columns }) => {
          const others = Object.entries(columns).filter(([name]) => name !== table);
          return { columns: Object.fromEntries(ids ? [...others, [table, ids]] : others) };
        }),
      setDisplay: (choice) => set(({ display }) => ({ display: { ...display, ...choice } })),
      addToWatchlist: (symbol) =>
        set(changeWatched((list) => (list.includes(symbol) ? list : [...list, symbol]))),
      removeFromWatchlist: (symbol) =>
        set(changeWatched((list) => list.filter((item) => item !== symbol))),
      moveInWatchlist: (symbol, by) =>
        set(
          changeWatched((list) => {
            const from = list.indexOf(symbol);
            const other = list[from + by];
            if (from < 0 || other === undefined) return list;
            return list.with(from, other).with(from + by, symbol);
          }),
        ),
      fitToMarket: (priced, listed = []) =>
        set(({ symbol, watchlist }) => {
          const known = new Set([...priced, ...listed]);
          if (!known.size) return {};
          // With no price at all there is nothing better to offer, so the list stays.
          const kept =
            !priced.length || !watchlist.length || watchlist.some((item) => known.has(item))
              ? watchlist
              : startingWatchlist(priced);
          const first = kept.find((item) => known.has(item)) ?? priced[0] ?? symbol;
          return { watchlist: kept, symbol: known.has(symbol) ? symbol : first };
        }),
      dropInvented: (invented) =>
        set((state) => {
          const made = new Set(invented);
          const real = (list: string[]) => {
            if (!list.some((item) => made.has(item))) return list;
            const kept = list.filter((item) => !made.has(item));
            return kept.length ? kept : [...FIRST_WATCHLIST];
          };
          const watchlist = real(state.watchlist);
          const watchlists = state.watchlists.map((item) => {
            const symbols = real(item.symbols);
            return symbols === item.symbols ? item : { ...item, symbols };
          });
          const changed = watchlists.some((item, index) => item !== state.watchlists[index]);
          const next = { watchlist, watchlists: changed ? watchlists : state.watchlists };
          const [first = "RELIANCE"] = watchedIn({ ...next, openList: state.openList });
          return { ...next, symbol: made.has(state.symbol) ? first : state.symbol };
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

/** What every window of a person shares. The rest belongs to the one window. */
const sharedIn = ({
  watchlist,
  watchlistSaved,
  watchlists,
  screens,
  columns,
  display,
  settingsSaved,
}: Preferences) => ({
  watchlist,
  watchlistSaved,
  watchlists,
  screens,
  columns,
  display,
  settingsSaved,
});

/**
 * Takes over the watchlists and other shared settings when another tab changes them. Without this,
 * the next change here would undo that one. Each tab keeps its own symbol, panels and arrangement.
 * Returns how to stop.
 */
export function followOtherTabs(): () => void {
  window.addEventListener("storage", takeShared);
  return () => window.removeEventListener("storage", takeShared);
}

function takeShared({ key, newValue }: StorageEvent): void {
  if (key !== personalKey("harness.preferences") || !newValue) return;
  const kept = (JSON.parse(newValue) as { state?: Partial<Preferences> }).state ?? {};
  if (!kept.watchlist) return;
  const now = usePreferences.getState();
  const next = sharedIn({ ...usePreferences.getInitialState(), ...kept });
  // Setting equal ones would answer the other tab, which would answer this one, and so on.
  if (JSON.stringify(next) !== JSON.stringify(sharedIn(now))) usePreferences.setState(next);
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

interface TicketRequest {
  symbol: string;
  side: Side;
  quantity?: number;
  price?: number;
  type?: OrderType;
  trigger?: number;
}

/** Requests from one panel to another. Not kept after a reload. */
interface Intents {
  /** Fills in the order ticket. `id` changes every time, so the same request twice still counts. */
  ticket: (TicketRequest & { id: number }) | null;
  /** Puts a question in the chat box. The person still presses send. */
  chatDraft: { id: number; text: string } | null;
  /** The backtest the results panel should open. */
  backtestId: string | null;
  /** A trade of a backtest to mark on the chart. A new object each time, so asking twice still counts. */
  chartTrade: BacktestTrade | null;
  /** The research run the research panel should open. */
  researchId: string | null;
  /** The panel to bring to the front. A new object each time, so asking twice still counts. */
  panel: { id: AnyPanel } | null;
  /** Fills in the form for a new alert. The person still presses Add. */
  alertDraft: { id: number; symbol: string; side: "above" | "below"; level: number } | null;
  /** The view of Positions to open. It lives in the address, so `use-url-sync.ts` puts it there. */
  portfolio: { view: PortfolioView } | null;
  /** The drawing tool in hand. The next press on the chart places a point with it. */
  drawTool: DrawingKind | null;
  openPanel: (id: AnyPanel | OldPanel) => void;
  startDrawing: (kind: DrawingKind) => void;
  openTicket: (ticket: TicketRequest) => void;
  askInChat: (text: string) => void;
  openAlert: (alert: { symbol: string; side: "above" | "below"; level: number }) => void;
  openBacktest: (id: string) => void;
  showTrade: (trade: BacktestTrade) => void;
  openResearch: (id: string) => void;
}

let nextId = 1;

export const useIntents = create<Intents>()((set) => ({
  ticket: null,
  chatDraft: null,
  backtestId: null,
  chartTrade: null,
  researchId: null,
  panel: null,
  alertDraft: null,
  portfolio: null,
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
  showTrade: (trade) => {
    set({ chartTrade: { ...trade }, panel: { id: "chart" } });
    // A backtest trades once a day, at the close.
    usePreferences.setState({ symbol: trade.symbol, timeframe: "1d" });
    reveal("chart");
  },
  openResearch: (researchId) => {
    set({ researchId, panel: { id: "research" } });
    reveal("research");
  },
}));
