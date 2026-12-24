import { useQueryState } from "nuqs";
import { useEffect } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, keptForPerson } from "@/lib/belongings";

import { isStockFilter, STOCKS_PARAM, type StockFilter } from "./url-params";

/** Which stocks this person reads news about, kept in this browser. */
export const useNewsSettings = create<{
  stocks: StockFilter;
  setStocks: (stocks: StockFilter) => void;
}>()(
  persist((set) => ({ stocks: "all", setStocks: (stocks) => set({ stocks }) }), {
    name: "harness.news",
    storage: keptForPerson(),
    version: 2,
    // Version 1 said "mine" for the watchlist.
    migrate: (old) => {
      const stocks = (old as { stocks?: unknown } | null)?.stocks;
      if (stocks === "mine") return { stocks: "watchlist" };
      return { stocks: isStockFilter(stocks) ? stocks : "all" };
    },
  }),
);
belongsToPerson(useNewsSettings);

/** The address wins. Without one there, the last choice goes into it, so that it always says what shows. */
export function useStockFilter(): [StockFilter, (stocks: StockFilter) => void] {
  const [asked, setAsked] = useQueryState("news_stocks", STOCKS_PARAM);
  const { stocks: kept, setStocks: keep } = useNewsSettings();
  useEffect(() => {
    if (asked === null && kept !== "all") void setAsked(kept);
  }, [asked, kept, setAsked]);
  return [
    asked ?? kept,
    (next) => {
      keep(next);
      void setAsked(next === "all" ? null : next);
    },
  ];
}
