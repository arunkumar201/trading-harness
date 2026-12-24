import { readLayout, readLayouts } from "../layout";
import type { Layout, SavedWatchlist } from "../types";
import { list, nullable, number, object, ShapeError, type Decode } from "./decode";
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
