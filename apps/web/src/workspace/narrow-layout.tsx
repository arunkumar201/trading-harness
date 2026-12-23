import { useEffect, useState } from "react";

import { PanelTabs } from "./panel-tabs";
import type { PanelId } from "./panels";
import { useIntents } from "./preferences";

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
  "news",
  "audit",
  "data",
] as const satisfies readonly PanelId[];

/** Phones and small windows: one panel at a time. Follows the person to where their tap leads. */
export function NarrowLayout() {
  const [open, setOpen] = useState<(typeof IDS)[number]>("chart");

  useEffect(
    () =>
      useIntents.subscribe((now, before) => {
        if (now.ticket && now.ticket !== before.ticket) setOpen("trade");
        else if (now.chatDraft && now.chatDraft !== before.chatDraft) setOpen("chat");
        else if (now.panel && now.panel !== before.panel) setOpen(now.panel.id);
      }),
    [],
  );

  return <PanelTabs label="Panels" ids={IDS} value={open} onChange={setOpen} />;
}
