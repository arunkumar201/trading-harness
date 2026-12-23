import { create } from "zustand";
import { persist } from "zustand/middleware";

import { rememberFocus } from "../focus-return";
import { readLayout, type Layout } from "./layout";

export const MOST_LAYOUTS = 30;

interface Layouts {
  saved: readonly Layout[];
  /** Replaces the layout of the same name. False when there is no room for another one. */
  save: (layout: Layout) => boolean;
  remove: (name: string) => void;
}

/** Upper and lower case count as the same name, because the search box can't tell them apart. */
export const sameName = (a: string, b: string): boolean => a.toLowerCase() === b.toLowerCase();

function readSaved(state: unknown): Layout[] {
  const saved = (state as { saved?: unknown } | undefined)?.saved;
  if (!Array.isArray(saved)) return [];
  return saved.flatMap((item) => {
    try {
      return [readLayout(item)];
    } catch {
      return [];
    }
  });
}

/** Named layouts, kept in this browser. */
export const useLayouts = create<Layouts>()(
  persist(
    (set, get) => ({
      saved: [],
      save: (layout) => {
        const others = get().saved.filter((item) => !sameName(item.name, layout.name));
        if (others.length >= MOST_LAYOUTS) return false;
        set({ saved: [...others, layout].sort((a, b) => a.name.localeCompare(b.name)) });
        return true;
      },
      remove: (name) => set(({ saved }) => ({ saved: saved.filter((item) => item.name !== name) })),
    }),
    {
      name: "harness.layouts",
      version: 1,
      merge: (state, current) => ({ ...current, saved: readSaved(state) }),
    },
  ),
);

export const useLayoutsDialog = create<{ open: boolean }>()(() => ({ open: false }));
export const openLayouts = () => {
  rememberFocus();
  useLayoutsDialog.setState({ open: true });
};
export const closeLayouts = () => useLayoutsDialog.setState({ open: false });
