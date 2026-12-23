import { useCallback, useEffect, useMemo, useState, type RefObject } from "react";
import { createStore, type StoreApi } from "zustand/vanilla";

import { newUuid } from "@/lib/uuid";
import { useIntents, type DrawingKind } from "@/workspace/preferences";

import type { ChartEngine } from "../chart-engine";
import { describeDrawing, type Drawing, type Point } from "./drawing";
import { MOST_DRAWINGS, useDrawings } from "./store";

/** The drawing in progress. */
export interface Placing {
  /** The first of two points, once it is set. */
  start: Point | null;
  /** Where the next point would go. */
  cursor: Point | null;
  /** What happened last, for a screen reader. */
  said: string;
}

const NOTHING = { start: null, cursor: null };
const MANY = 5;

const between = (kind: DrawingKind, from: Point, to: Point, id: string): Drawing =>
  kind === "level" ? { id, kind, price: to.price } : { id, kind, from, to };

/** Places the points of a drawing with the pointer or the keyboard. */
export function usePlacing(engine: RefObject<ChartEngine | null>, symbol: string | undefined) {
  const tool = useIntents((state) => state.drawTool);
  const [store] = useState<StoreApi<Placing>>(() =>
    createStore<Placing>(() => ({ ...NOTHING, said: "" })),
  );

  const show = useCallback(
    (cursor: Point | null, byKey: boolean) => {
      const { start } = store.getState();
      const chart = engine.current;
      const kind = useIntents.getState().drawTool;
      store.setState({ cursor });
      if (!chart) return;
      const draft = kind && cursor && (start || kind === "level");
      chart.setDraft(draft ? between(kind, start ?? cursor, cursor, "draft") : null);
      if (byKey && cursor) chart.showCursor(cursor);
      if (!cursor) chart.hideCursor();
    },
    [engine, store],
  );

  const stop = useCallback(
    (said: string) => {
      store.setState({ ...NOTHING, said });
      useIntents.setState({ drawTool: null });
    },
    [store],
  );

  const place = useCallback(
    (point: Point) => {
      const kind = useIntents.getState().drawTool;
      const { start } = store.getState();
      if (!kind || symbol === undefined) return;
      if (kind !== "level" && !start) {
        store.setState({ start: point });
        show(point, false);
        return;
      }
      // The same point twice is no line.
      if (start && start.time === point.time && start.price === point.price) return;
      const drawing = between(kind, start ?? point, point, newUuid());
      const added = useDrawings.getState().add(symbol, drawing);
      stop(
        added
          ? `Added: ${describeDrawing(drawing)}.`
          : `Not added. A stock can have ${MOST_DRAWINGS} drawings. Delete one first.`,
      );
    },
    [show, stop, store, symbol],
  );

  // A new tool or another stock starts again, and leaving takes the half-made drawing away.
  useEffect(() => {
    if (!tool || symbol === undefined) return;
    store.setState({ ...NOTHING, said: "" });
    return () => {
      store.setState(NOTHING);
      show(null, false);
    };
  }, [tool, symbol, show, store]);

  /** What a key does while a tool is in hand. Null for the keys that keep their usual work. */
  const keyAction = useCallback(
    (key: string, shift: boolean): (() => void) | null => {
      const chart = engine.current;
      if (!chart || !useIntents.getState().drawTool) return null;
      const by = shift ? MANY : 1;
      const move = (bars: number, steps: number) => () =>
        show(chart.movePoint(store.getState().cursor, bars * by, steps * by), true);
      switch (key) {
        case "ArrowLeft":
          return move(-1, 0);
        case "ArrowRight":
          return move(1, 0);
        case "ArrowUp":
          return move(0, 1);
        case "ArrowDown":
          return move(0, -1);
        case "Enter":
          return () => {
            const { cursor } = store.getState();
            if (cursor) place(cursor);
            else move(0, 0)();
          };
        case "Escape":
          return () => stop("Stopped drawing.");
        default:
          return null;
      }
    },
    [engine, place, show, stop, store],
  );

  return useMemo(
    () => ({
      tool,
      store,
      keyAction,
      hover: (point: Point) => {
        if (useIntents.getState().drawTool) show(point, false);
      },
      place,
    }),
    [tool, store, keyAction, show, place],
  );
}
