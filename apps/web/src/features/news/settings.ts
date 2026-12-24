import { create } from "zustand";
import { persist } from "zustand/middleware";

/** "all", "mine" for the watchlist, or a sector as "sector:Banks". */
export type StockScope = "all" | "mine" | `sector:${string}`;

export const sectorOf = (scope: StockScope): string | undefined =>
  scope.startsWith("sector:") ? scope.slice("sector:".length) : undefined;

export const isScope = (value: string): value is StockScope =>
  value === "all" || value === "mine" || value.startsWith("sector:");

/** Which stocks this person reads news about, kept in this browser. */
export const useNewsSettings = create<{
  stocks: StockScope;
  setStocks: (stocks: StockScope) => void;
}>()(
  persist((set) => ({ stocks: "all", setStocks: (stocks) => set({ stocks }) }), {
    name: "harness.news",
    version: 1,
  }),
);
