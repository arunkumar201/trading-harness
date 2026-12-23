import { useVirtualizer } from "@tanstack/react-virtual";
import { useRef } from "react";

/** A table this short is drawn whole. */
const DRAWN_WHOLE = 100;

/**
 * Which rows of a long table to draw: the ones in view and a few around them. Rows may differ in
 * height, so give each drawn row `ref={measure}` and `data-index={index}`.
 */
export function useRowWindow(
  count: number,
  rowHeight: number,
  keyOf: (index: number) => string | number,
) {
  const scroller = useRef<HTMLDivElement>(null);
  const windowed = count > DRAWN_WHOLE;
  // oxlint-disable-next-line react/incompatible-library
  const virtualizer = useVirtualizer({
    count,
    enabled: windowed,
    getScrollElement: () => scroller.current,
    estimateSize: () => rowHeight,
    getItemKey: keyOf,
    overscan: 8,
  });
  if (!windowed) {
    const indexes = Array.from({ length: count }, (_, index) => index);
    return { scroller, indexes, before: 0, after: 0, measure: undefined };
  }
  const rows = virtualizer.getVirtualItems();
  return {
    scroller,
    indexes: rows.map(({ index }) => index),
    before: rows[0]?.start ?? 0,
    after: virtualizer.getTotalSize() - (rows.at(-1)?.end ?? 0),
    measure: virtualizer.measureElement,
  };
}
