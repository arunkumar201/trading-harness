import { useEffect } from "react";

import { useAssistantView } from "@/features/chat";

import { openDialog } from "./dialogs";
import { focusPanel } from "./focus-panel";
import { openPalette } from "./palette-store";
import { useIntents, usePreferences, type AnyPanel } from "./preferences";

/** Every key that works in the whole workspace, for the list that `?` opens. */
export const SHORTCUTS: readonly { title: string; keys: readonly (readonly [string, string])[] }[] =
  [
    {
      title: "Anywhere",
      keys: [
        ["Ctrl K or ⌘ K", "Find a stock, a panel or an action"],
        ["Ctrl Shift Backspace", "Stop paper trading at once"],
        ["Alt 1", "Watchlist or screener"],
        ["Alt 2", "Chart"],
        ["Alt 3", "Positions, orders and the other tabs under the chart"],
        ["Alt 4", "Order ticket"],
        ["Alt 5", "AI view"],
        ["Alt 6", "Chat"],
      ],
    },
    {
      title: "Single keys, while no box is open for typing",
      keys: [
        ["/", "Find a stock, a panel or an action"],
        ["B", "Fill the ticket to buy the stock on the chart"],
        ["S", "Fill the ticket to sell it"],
        ["?", "This list"],
      ],
    },
    {
      title: "In the watchlist",
      keys: [
        ["↑ ↓", "Move between stocks"],
        ["Enter", "Open the stock on the chart"],
        ["Alt ↑ or Alt ↓", "Move the stock up or down"],
        ["Delete", "Take the stock off the list"],
      ],
    },
    {
      title: "In the order ticket",
      keys: [
        ["Enter", "Review the order. A second press places it"],
        ["Esc", "Back from the review"],
      ],
    },
  ];

const IS_MAC = navigator.platform.startsWith("Mac");
const TYPING = "input, textarea, select, [contenteditable=true]";
const IN_FRONT = "[role=dialog], [role=alertdialog], [role=menu], [role=listbox]";

/** What Alt with a digit opens. The tabs of a section open as they were left. */
function panelAt(digit: string): AnyPanel | null {
  const { leftTab, dockTab } = usePreferences.getState();
  const panels: Record<string, AnyPanel> = {
    Digit1: leftTab,
    Digit2: "chart",
    Digit3: dockTab,
    Digit4: "trade",
    Digit5: "predictions",
    Digit6: "chat",
  };
  return panels[digit] ?? null;
}

/**
 * The keys of the workspace. None places, confirms or cancels an order: B and S only fill in the
 * ticket. A key that a panel has used already is left alone.
 */
export function useShortcuts(): void {
  // The assistant has the whole window, with no ticket or panels to go to.
  const { isOpen: isAssistant } = useAssistantView();
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey) return;
      if (document.querySelector(IN_FRONT)) return;
      const isTyping = event.target instanceof Element && event.target.closest(TYPING) !== null;
      const inChart =
        event.target instanceof Element && event.target.closest("[role=application]") !== null;
      const { openPanel, openTicket } = useIntents.getState();
      const { symbol, singleKeys } = usePreferences.getState();
      const run = (work: () => void) => {
        event.preventDefault();
        work();
      };

      if (event.altKey) {
        // On a Mac, Alt with a digit types a sign.
        const id = event.shiftKey || (IS_MAC && isTyping) ? null : panelAt(event.code);
        if (!id || isAssistant) return;
        run(() => {
          openPanel(id);
          focusPanel(id);
        });
        return;
      }
      if (!singleKeys || isTyping) return;
      if (event.key === "/") run(openPalette);
      else if (event.key === "?") run(() => openDialog("shortcuts"));
      else if (isAssistant || event.shiftKey) return;
      // The chart has these keys itself, and keeps them off while something is drawn.
      else if (inChart) return;
      else if (event.key === "b") run(() => openTicket({ symbol, side: "BUY" }));
      else if (event.key === "s") run(() => openTicket({ symbol, side: "SELL" }));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isAssistant]);
}
