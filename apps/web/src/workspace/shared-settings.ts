import { sameName } from "@/api/layout";
import type { DisplayChoice, NamedWatchlist, SavedScreen, SavedWorkspace } from "@/api/types";

/**
 * What stays the same in every window of a person: other watchlists, saved screens, columns, and how
 * they read times and numbers.
 */
export type SharedSettings = Pick<SavedWorkspace, "columns" | "watchlists" | "screens"> & {
  display: DisplayChoice;
};

/** Everything as the company has it. */
export const NO_CHOICE: DisplayChoice = { time_zone: null, numbers: null, first_market: null };

export const NO_SETTINGS: SharedSettings = {
  columns: {},
  watchlists: [],
  screens: [],
  display: NO_CHOICE,
};

/** The part of what an account has that every window shares. */
export const sharedOf = ({
  columns,
  watchlists,
  screens,
  display,
}: SavedWorkspace): SharedSettings => ({
  columns,
  watchlists,
  screens,
  display: display ?? NO_CHOICE,
});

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

function mergeDisplay(
  // A browser may have kept one from before people could choose these.
  base: DisplayChoice | undefined,
  mine: DisplayChoice,
  theirs: DisplayChoice,
): DisplayChoice {
  const pick = <Key extends keyof DisplayChoice>(key: Key): DisplayChoice[Key] =>
    mine[key] === (base ?? NO_CHOICE)[key] ? theirs[key] : mine[key];
  return {
    time_zone: pick("time_zone"),
    numbers: pick("numbers"),
    first_market: pick("first_market"),
  };
}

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
    display: mergeDisplay(base.display, mine.display, theirs.display),
  };
}

export const sameSettings = (a: SharedSettings, b: SharedSettings): boolean =>
  isSame(a.watchlists, b.watchlists) &&
  isSame(a.screens, b.screens) &&
  isSame(toItems(a.columns), toItems(b.columns)) &&
  a.display?.time_zone === b.display?.time_zone &&
  a.display?.numbers === b.display?.numbers &&
  a.display?.first_market === b.display?.first_market;
