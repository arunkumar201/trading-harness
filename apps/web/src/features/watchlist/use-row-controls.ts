import { useCallback, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { labelOf } from "@/lib/instrument";
import { useIntents, usePreferences } from "@/workspace/preferences";

import type { RowAction } from "./row-menu";

function restore(symbol: string, index: number): void {
  usePreferences.setState(({ watchlist }) =>
    watchlist.includes(symbol) ? {} : { watchlist: watchlist.toSpliced(index, 0, symbol) },
  );
}

/**
 * Focus, order and removal for the rows. The handlers read the list when they run, so they
 * change only with the role and memoised rows stay still.
 */
export function useRowControls(watchlist: readonly string[], canTrade: boolean) {
  const listRef = useRef<HTMLUListElement>(null);
  const addRef = useRef<HTMLInputElement>(null);
  /** The row to focus once the changed list is on screen. */
  const pending = useRef<string | null>(null);
  const [focused, setFocused] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");

  const focusRow = useCallback((symbol: string | undefined) => {
    const rows = listRef.current?.querySelectorAll<HTMLElement>("[data-row]") ?? [];
    const row = [...rows].find((element) => element.dataset.row === symbol);
    row?.focus();
  }, []);

  useLayoutEffect(() => {
    if (pending.current === null) return;
    if (watchlist.length) focusRow(pending.current);
    else addRef.current?.focus();
    pending.current = null;
  }, [watchlist, focusRow]);

  const onAction = useCallback(
    (symbol: string, action: RowAction) => {
      const { watchlist: list, moveInWatchlist, removeFromWatchlist } = usePreferences.getState();
      const index = list.indexOf(symbol);
      if (action === "buy" || action === "sell") {
        if (canTrade) {
          useIntents.getState().openTicket({ symbol, side: action === "buy" ? "BUY" : "SELL" });
        }
      } else if (action === "remove") {
        if (index < 0) return;
        pending.current = list[index + 1] ?? list[index - 1] ?? "";
        removeFromWatchlist(symbol);
        toast(`${labelOf(symbol)} removed from the watchlist`, {
          // Sonner puts focus back where it was before the toast.
          action: { label: "Undo", onClick: () => restore(symbol, index) },
        });
      } else {
        const by = action === "up" ? -1 : 1;
        if (list[index + by] === undefined) return;
        pending.current = symbol;
        moveInWatchlist(symbol, by);
        setAnnouncement(`${labelOf(symbol)} is now ${index + by + 1} of ${list.length}`);
      }
    },
    [canTrade],
  );

  const onKeyDown = useCallback(
    (event: KeyboardEvent, symbol: string) => {
      const { watchlist: list } = usePreferences.getState();
      const index = list.indexOf(symbol);
      const run = (work: () => void) => {
        event.preventDefault();
        work();
      };
      if (event.altKey && !event.ctrlKey && !event.metaKey) {
        if (event.key === "ArrowUp") run(() => onAction(symbol, "up"));
        if (event.key === "ArrowDown") run(() => onAction(symbol, "down"));
        return;
      }
      // Ctrl+S and the like belong to the browser.
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      switch (event.key) {
        case "ArrowUp":
          return run(() => focusRow(list[index - 1]));
        case "ArrowDown":
          return run(() => focusRow(list[index + 1]));
        case "Home":
          return run(() => focusRow(list[0]));
        case "End":
          return run(() => focusRow(list.at(-1)));
        case "Delete":
          return run(() => onAction(symbol, "remove"));
        case "b":
        case "B":
          return run(() => onAction(symbol, "buy"));
        case "s":
        case "S":
          return run(() => onAction(symbol, "sell"));
      }
    },
    [focusRow, onAction],
  );

  return { listRef, addRef, focused, onFocus: setFocused, onAction, onKeyDown, announcement };
}
