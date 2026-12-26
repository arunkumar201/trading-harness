import { readLayout, readLayouts } from "../layout";
import type {
  DisplayChoice,
  Layout,
  NamedWatchlist,
  SavedScreen,
  SavedWatchlist,
  SavedWorkspace,
  WorkspaceState,
} from "../types";
import {
  flag,
  list,
  map,
  nullable,
  number,
  object,
  oneOf,
  ShapeError,
  text,
  type Decode,
} from "./decode";
import { stockKey } from "./market-shapes";

const anything: Decode<unknown> = (value) => value;

export const layout: Decode<Layout> = (value, path) => {
  try {
    return readLayout(value);
  } catch {
    throw new ShapeError(path);
  }
};

/** A layout that this version can't read is left out, so the others can still be opened. */
export const layoutList = object<{ layouts: Layout[] }>({
  layouts: (value, path) => readLayouts(list(anything)(value, path)),
});

export const savedWatchlist = object<SavedWatchlist>({
  symbols: nullable(list(stockKey)),
  version: number,
});

const names = map(list(text));

export const workspaceState = object<WorkspaceState>({
  version: number,
  workspace: nullable(
    object<SavedWorkspace>({
      arrangement: nullable(
        object<NonNullable<SavedWorkspace["arrangement"]>>({
          sections: names,
          sizes: map(map(number)),
        }),
      ),
      columns: names,
      watchlists: list(object<NamedWatchlist>({ name: text, symbols: list(stockKey) })),
      screens: list(
        object<SavedScreen>({
          name: text,
          exchange: nullable(oneOf(["NSE", "BSE"])),
          text,
          sector: nullable(text),
          presets: list(text),
          sort: text,
          descending: flag,
        }),
      ),
      display: nullable(
        object<DisplayChoice>({
          time_zone: nullable(text),
          numbers: nullable(oneOf(["indian", "western"])),
          first_market: nullable(oneOf(["NSE", "BSE"])),
        }),
      ),
    }),
  ),
});
