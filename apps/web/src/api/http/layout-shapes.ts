import { readLayout, readLayouts } from "../layout";
import type { Layout } from "../types";
import { list, object, ShapeError, type Decode } from "./decode";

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
