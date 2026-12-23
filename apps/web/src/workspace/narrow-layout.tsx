import { useQueryState } from "nuqs";
import { useCallback, useEffect } from "react";

import { useIsAdmin } from "@/api/roles";

import { PanelTabs } from "./panel-tabs";
import type { PanelId } from "./panels";
import { tabFor, useIntents, usePreferences } from "./preferences";
import { PANEL_PARAM } from "./url-params";

const IDS = [
  "watchlist",
  "chart",
  "trade",
  "positions",
  "performance",
  "orders",
  "chat",
  "screener",
  "risk",
  "alerts",
  "predictions",
  "backtests",
  "research",
  "news",
  "audit",
  "data",
] as const satisfies readonly PanelId[];
const ADMIN_IDS = [...IDS, "admin"] as const;

/** Phones and small windows: one panel at a time. Follows the person to where their tap leads. */
export function NarrowLayout() {
  const [open, setPanel] = useQueryState("panel", PANEL_PARAM.withDefault("chart"));
  const isAdmin = useIsAdmin();

  const setOpen = useCallback(
    (id: PanelId) => {
      // Asking again for the open one must not add a step to the history.
      if (id !== open) void setPanel(id, { history: "push" });
      // So that a wider window, or this address in one, opens the same panel.
      usePreferences.setState(tabFor(id));
    },
    [open, setPanel],
  );

  useEffect(
    () =>
      useIntents.subscribe((now, before) => {
        if (now.ticket && now.ticket !== before.ticket) setOpen("trade");
        else if (now.chatDraft && now.chatDraft !== before.chatDraft) setOpen("chat");
        else if (now.panel && now.panel !== before.panel) setOpen(now.panel.id);
      }),
    [setOpen],
  );

  return (
    <PanelTabs
      label="Panels"
      ids={isAdmin ? ADMIN_IDS : IDS}
      value={open === "admin" && !isAdmin ? "chart" : open}
      onChange={setOpen}
    />
  );
}
