import { useEffect, useState } from "react";

import { PanelTabs } from "./panel-tabs";
import type { PanelId } from "./panels";
import { useIntents, usePreferences } from "./preferences";

const IDS = [
  "watchlist",
  "chart",
  "trade",
  "positions",
  "orders",
  "chat",
  "screener",
  "alerts",
  "backtests",
  "news",
] as const satisfies readonly PanelId[];

/** Phones and small windows: one panel at a time. Follows the person to where their tap leads. */
export function NarrowLayout() {
  const [open, setOpen] = useState<(typeof IDS)[number]>("chart");

  useEffect(
    () =>
      usePreferences.subscribe((now, before) => {
        if (now.symbol !== before.symbol) setOpen("chart");
      }),
    [],
  );
  useEffect(
    () =>
      useIntents.subscribe((now, before) => {
        if (now.ticket && now.ticket !== before.ticket) setOpen("trade");
        else if (now.chatDraft && now.chatDraft !== before.chatDraft) setOpen("chat");
        else if (now.backtestId && now.backtestId !== before.backtestId) setOpen("backtests");
        else if (now.panel && now.panel !== before.panel) setOpen(now.panel.id);
      }),
    [],
  );

  return <PanelTabs label="Panels" ids={IDS} value={open} onChange={setOpen} />;
}
