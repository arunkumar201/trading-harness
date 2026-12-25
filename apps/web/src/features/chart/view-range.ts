export interface LogicalRange {
  from: number;
  to: number;
}

const FEWEST_BARS = 5;

/** Makes the range wider or narrower and keeps its right edge, where the newest bars are. */
export function zoomRange(range: LogicalRange, factor: number): LogicalRange {
  const width = Math.max(FEWEST_BARS, (range.to - range.from) * factor);
  return { from: range.to - width, to: range.to };
}

/**
 * Where a view belongs after a reload. If the newest bar was in view it stays in view. If the person
 * had scrolled back, the same bars stay in place even when the backend sends a longer history.
 */
export function carryRange(
  range: LogicalRange,
  before: readonly { time: number }[],
  after: readonly { time: number }[],
): LogicalRange {
  const lastBefore = before.length - 1;
  let shift = after.length - before.length;
  if (range.to < lastBefore) {
    const index = Math.min(lastBefore, Math.max(0, Math.round(range.from)));
    const time = before[index]?.time;
    const found = after.findIndex((bar) => bar.time === time);
    if (found >= 0) shift = found - index;
  }
  return { from: range.from + shift, to: range.to + shift };
}

const MARGIN_BARS = 10;

/** Holds both bars, with some room beside them. */
export const spanRange = (from: number, to: number): LogicalRange => ({
  from: from - MARGIN_BARS,
  to: to + MARGIN_BARS,
});

/** Slides the view just far enough to hold a bar. The same range comes back when it already does. */
export function revealBar<Range extends LogicalRange>(
  range: Range,
  index: number,
): Range | LogicalRange {
  if (index >= range.from && index <= range.to) return range;
  const shift = Math.min(0, index - range.from) + Math.max(0, index - range.to);
  return { from: range.from + shift, to: range.to + shift };
}
