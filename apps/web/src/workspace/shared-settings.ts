import { sameName } from "@/api/layout";
import type { NamedWatchlist, SavedScreen, SavedWorkspace } from "@/api/types";

/** What stays the same in every window of a person: other watchlists, saved screens and columns. */
export type SharedSettings = Pick<SavedWorkspace, "columns" | "watchlists" | "screens">;

export const NO_SETTINGS: SharedSettings = { columns: {}, watchlists: [], screens: [] };

// As much as the backend takes.
export const MOST_LISTS = 20;
export const MOST_LISTED = 100;
export const MOST_SCREENS = 30;

const isSame = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Three versions of one kind of thing. What changed here since `base` counts, and else `theirs`. */
function mergeItems<Item extends { name: string }>(
  base: readonly Item[],
  mine: readonly Item[],
  theirs: readonly Item[],
  most: number,
): Item[] {
  const find = (items: readonly Item[], name: string) =>
    items.find((item) => sameName(item.name, name));
  const names = [...theirs, ...mine.filter(({ name }) => !find(theirs, name))];
  return names
    .flatMap(({ name }) => {
      const here = find(mine, name);
      const kept = isSame(here, find(base, name)) ? find(theirs, name) : here;
      return kept ?? [];
    })
    .slice(0, most);
}

const toItems = (columns: SharedSettings["columns"]) =>
  Object.entries(columns).map(([name, ids]) => ({ name, ids }));

/** Joins what this browser changed since `base` with what the account has now. */
export function mergeSettings(
  base: SharedSettings,
  mine: SharedSettings,
  theirs: SharedSettings,
): SharedSettings {
  const columns = mergeItems(
    toItems(base.columns),
    toItems(mine.columns),
    toItems(theirs.columns),
    MOST_LISTS,
  );
  return {
    columns: Object.fromEntries(columns.map(({ name, ids }) => [name, ids])),
    watchlists: mergeItems<NamedWatchlist>(
      base.watchlists,
      mine.watchlists,
      theirs.watchlists,
      MOST_LISTS,
    ),
    screens: mergeItems<SavedScreen>(base.screens, mine.screens, theirs.screens, MOST_SCREENS),
  };
}

export const sameSettings = (a: SharedSettings, b: SharedSettings): boolean =>
  isSame(a.watchlists, b.watchlists) &&
  isSame(a.screens, b.screens) &&
  isSame(toItems(a.columns), toItems(b.columns));
