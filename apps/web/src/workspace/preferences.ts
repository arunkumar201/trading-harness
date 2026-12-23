import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { Side, Timeframe } from "@/api/types";

export type Theme = "system" | "dark" | "light";
export const LEFT_TABS = ["watchlist", "screener"] as const;
export type LeftTab = (typeof LEFT_TABS)[number];
export const DOCK_TABS = [
  "positions",
  "performance",
  "orders",
  "risk",
  "alerts",
  "predictions",
  "backtests",
  "research",
  "news",
  "audit",
  "data",
  "admin",
] as const;
export type DockTab = (typeof DOCK_TABS)[number];
/** On screen all the time in a wide window. A phone shows them one at a time, like the rest. */
export const FIXED_PANELS = ["chart", "trade", "chat"] as const;
export type FixedPanel = (typeof FIXED_PANELS)[number];
export type DrawingKind = "trend" | "level" | "range";

interface Preferences {
  theme: Theme;
  symbol: string;
  timeframe: Timeframe;
  watchlist: string[];
  leftTab: LeftTab;
  dockTab: DockTab;
  setTheme: (theme: Theme) => void;
  setSymbol: (symbol: string) => void;
  setTimeframe: (timeframe: Timeframe) => void;
  setLeftTab: (tab: LeftTab) => void;
  setDockTab: (tab: DockTab) => void;
  addToWatchlist: (symbol: string) => void;
  removeFromWatchlist: (symbol: string) => void;
  moveInWatchlist: (symbol: string, by: -1 | 1) => void;
  /** Moves off stocks this market doesn't have. A list with some known stocks is left alone. */
  fitToMarket: (symbols: readonly string[]) => void;
}

const STARTING_STOCKS = 8;

/**
 * What the person set up, kept in this browser. Never put prices, orders or secrets in here. The
 * address of the page holds the stock, the interval and the tabs too, and wins: see `use-url-sync.ts`.
 */
export const usePreferences = create<Preferences>()(
  persist(
    (set) => ({
      theme: "system",
      symbol: "RELIANCE",
      timeframe: "1d",
      watchlist: ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "ITC", "LT"],
      leftTab: "watchlist",
      dockTab: "positions",
      setTheme: (theme) => set({ theme }),
      setSymbol: (symbol) => {
        set({ symbol });
        useIntents.setState({ panel: { id: "chart" } });
      },
      setTimeframe: (timeframe) => set({ timeframe }),
      setLeftTab: (leftTab) => set({ leftTab }),
      setDockTab: (dockTab) => set({ dockTab }),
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
              : symbols.slice(0, STARTING_STOCKS);
          const first = kept.find((item) => known.has(item)) ?? symbols[0] ?? symbol;
          return { watchlist: kept, symbol: known.has(symbol) ? symbol : first };
        }),
    }),
    { name: "harness.preferences", version: 1 },
  ),
);

/**
 * Takes over the watchlist when another tab changes it. Without this, the next change here would undo
 * that one. Each tab keeps its own symbol and panels. Returns how to stop.
 */
export function followOtherTabs(): () => void {
  window.addEventListener("storage", takeWatchlist);
  return () => window.removeEventListener("storage", takeWatchlist);
}

function takeWatchlist({ key, newValue }: StorageEvent): void {
  if (key !== usePreferences.persist.getOptions().name || !newValue) return;
  const theirs = (JSON.parse(newValue) as { state?: Partial<Preferences> }).state?.watchlist;
  // Setting an equal list would answer the other tab, which would answer this one, and so on.
  if (!theirs || theirs.join() === usePreferences.getState().watchlist.join()) return;
  usePreferences.setState({ watchlist: theirs });
}

const isOneOf = <Id extends string>(ids: readonly Id[], id: string): id is Id =>
  ids.some((item) => item === id);

/** Which tab setting shows a panel. Empty for a panel that has no tab in a wide window. */
export const tabFor = (
  id: LeftTab | DockTab | FixedPanel,
): Partial<Pick<Preferences, "leftTab" | "dockTab">> => {
  if (isOneOf(LEFT_TABS, id)) return { leftTab: id };
  return isOneOf(DOCK_TABS, id) ? { dockTab: id } : {};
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
  panel: { id: LeftTab | DockTab | FixedPanel } | null;
  /** The drawing tool in hand. The next press on the chart places a point with it. */
  drawTool: DrawingKind | null;
  openPanel: (id: LeftTab | DockTab | FixedPanel) => void;
  startDrawing: (kind: DrawingKind) => void;
  openTicket: (ticket: { symbol: string; side: Side; quantity?: number; price?: number }) => void;
  askInChat: (text: string) => void;
  openBacktest: (id: string) => void;
  openResearch: (id: string) => void;
}

let nextId = 1;

export const useIntents = create<Intents>()((set) => ({
  ticket: null,
  chatDraft: null,
  backtestId: null,
  researchId: null,
  panel: null,
  drawTool: null,
  openPanel: (id) => {
    set({ panel: { id } });
    usePreferences.setState(tabFor(id));
  },
  startDrawing: (drawTool) => set({ drawTool, panel: { id: "chart" } }),
  openTicket: (ticket) => {
    set({ ticket: { id: nextId++, ...ticket } });
    usePreferences.setState({ symbol: ticket.symbol });
  },
  askInChat: (text) => set({ chatDraft: { id: nextId++, text } }),
  openBacktest: (backtestId) => {
    set({ backtestId, panel: { id: "backtests" } });
    usePreferences.setState({ dockTab: "backtests" });
  },
  openResearch: (researchId) => {
    set({ researchId, panel: { id: "research" } });
    usePreferences.setState({ dockTab: "research" });
  },
}));
