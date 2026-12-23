import { useStore } from "zustand";
import type { StoreApi } from "zustand/vanilla";

import type { DrawingKind } from "@/workspace/preferences";

import { describePoint, DRAWING_NAME } from "./drawing";
import type { Placing } from "./use-placing";

/** Says what to do next while drawing. It stays mounted, so a screen reader hears each change. */
export function PlacingStatus({
  tool,
  store,
}: {
  tool: DrawingKind | null;
  store: StoreApi<Placing>;
}) {
  const start = useStore(store, (state) => state.start);
  const cursor = useStore(store, (state) => state.cursor);
  const said = useStore(store, (state) => state.said);
  const step =
    tool === "level" ? "Pick a price" : start ? "Pick the second point" : "Pick the first point";
  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-8 z-10 flex justify-center px-2">
      <p
        role="status"
        aria-label="Drawing"
        className={
          tool
            ? "rounded-md border bg-popover px-2 py-1 text-center text-xs text-popover-foreground"
            : "sr-only"
        }
      >
        {tool
          ? `${DRAWING_NAME[tool]}. ${step}: click, or use the arrow keys and Enter. Escape stops.${
              cursor ? ` Now at ${describePoint(cursor)}.` : ""
            }`
          : said}
      </p>
    </div>
  );
}
