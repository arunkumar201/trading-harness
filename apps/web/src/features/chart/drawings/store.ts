import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, keptForPerson } from "@/lib/belongings";

import { readDrawing, type Drawing } from "./drawing";

export const MOST_DRAWINGS = 50;

type BySymbol = Record<string, readonly Drawing[]>;

interface Drawings {
  bySymbol: BySymbol;
  /** False when the stock has as many drawings as it can hold. */
  add: (symbol: string, drawing: Drawing) => boolean;
  remove: (symbol: string, id: string) => void;
}

const NONE: readonly Drawing[] = [];

/** Drops what can't be read and keeps the rest, so one broken drawing doesn't take the others. */
function readSaved(saved: unknown): BySymbol {
  const all = (saved as { bySymbol?: unknown } | undefined)?.bySymbol;
  if (typeof all !== "object" || all === null) return {};
  return Object.fromEntries(
    Object.entries(all)
      .map(([symbol, list]): [string, Drawing[]] => [
        symbol,
        Array.isArray(list)
          ? list
              .map(readDrawing)
              .filter((item) => item !== null)
              .slice(0, MOST_DRAWINGS)
          : [],
      ])
      .filter(([, list]) => list.length),
  );
}

/** Drawings of each stock, kept in this browser. The same ones show on every timeframe. */
export const useDrawings = create<Drawings>()(
  persist(
    (set, get) => ({
      bySymbol: {},
      add: (symbol, drawing) => {
        const list = get().bySymbol[symbol] ?? NONE;
        if (list.length >= MOST_DRAWINGS) return false;
        set(({ bySymbol }) => ({ bySymbol: { ...bySymbol, [symbol]: [...list, drawing] } }));
        return true;
      },
      remove: (symbol, id) =>
        set(({ bySymbol }) => {
          const { [symbol]: list = NONE, ...others } = bySymbol;
          const left = list.filter((item) => item.id !== id);
          return { bySymbol: left.length ? { ...others, [symbol]: left } : others };
        }),
    }),
    {
      name: "harness.drawings",
      storage: keptForPerson(),
      version: 1,
      merge: (saved, current) => ({ ...current, bySymbol: readSaved(saved) }),
    },
  ),
);
belongsToPerson(useDrawings);

export const useSymbolDrawings = (symbol: string | undefined): readonly Drawing[] =>
  useDrawings((state) => (symbol === undefined ? NONE : (state.bySymbol[symbol] ?? NONE)));
