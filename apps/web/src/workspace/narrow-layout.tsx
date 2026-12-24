import {
  BotIcon,
  BriefcaseIcon,
  ChartCandlestickIcon,
  EllipsisIcon,
  ListIcon,
  ReceiptTextIcon,
  type LucideIcon,
} from "lucide-react";
import { useQueryState } from "nuqs";
import { useCallback, useEffect } from "react";

import { INTEGRATION_TABS } from "@/features/integrations/panels";
import { MarketStrip } from "@/features/market";
import { cn } from "@/lib/utils";

import { useIsAllowed } from "./allowed";
import { PanelTabs, UnreadAlerts } from "./panel-tabs";
import { panelTitle, PanelView } from "./panels";
import { placeOf, tabFor, useIntents, usePreferences, type AnyPanel } from "./preferences";
import { PANEL_PARAM } from "./url-params";

/** A place at the foot of the screen, with its panels. */
interface Place {
  name: string;
  icon: LucideIcon;
  panels: readonly [AnyPanel, ...AnyPanel[]];
}
const CHART: Place = { name: "Chart", icon: ChartCandlestickIcon, panels: ["chart"] };
const PLACES: readonly Place[] = [
  { name: "Market", icon: ListIcon, panels: ["watchlist", "movers", "screener", "leads"] },
  CHART,
  { name: "Trade", icon: ReceiptTextIcon, panels: ["trade"] },
  { name: "Portfolio", icon: BriefcaseIcon, panels: ["positions", "orders"] },
  { name: "AI", icon: BotIcon, panels: ["predictions", "chat"] },
  {
    name: "More",
    icon: EllipsisIcon,
    panels: [
      "alerts",
      "news",
      "research",
      "backtests",
      "audit",
      "data",
      ...INTEGRATION_TABS,
      "admin",
    ],
  },
];

/** Phones and small windows: one panel at a time. Follows the person to where their tap leads. */
export function NarrowLayout() {
  const [asked, setPanel] = useQueryState("panel", PANEL_PARAM.withDefault("chart"));
  const isAllowed = useIsAllowed();
  const wanted = placeOf(asked).panel;
  const open = isAllowed(wanted) ? wanted : "chart";

  const setOpen = useCallback(
    (id: AnyPanel) => {
      // Asking again for the open one must not add a step to the history.
      if (id !== asked) void setPanel(id, { history: "push" });
      // So that a wider window, or this address in one, opens the same panel.
      usePreferences.setState(tabFor(id));
    },
    [asked, setPanel],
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

  const place = PLACES.find(({ panels: inside }) => inside.includes(open)) ?? CHART;
  const panels = place.panels.filter(isAllowed);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* The headings inside the panels start one level below this. */}
      <h2 className="sr-only">{panelTitle(open)}</h2>
      {place.name === "Market" && <MarketStrip />}
      <div className="min-h-0 flex-1">
        {panels.length > 1 ? (
          <PanelTabs label={place.name} ids={panels} value={open} onChange={setOpen} />
        ) : (
          <section
            // The chart is a region by that name itself.
            aria-label={open === "chart" ? undefined : place.name}
            data-panel={open}
            tabIndex={-1}
            className="h-full bg-card outline-none"
          >
            <PanelView id={open} />
          </section>
        )}
      </div>
      <nav
        aria-label="Places"
        className="flex shrink-0 border-t bg-card pb-[env(safe-area-inset-bottom)]"
      >
        {PLACES.map(({ name, icon: Icon, panels: inside }) => {
          const isOpen = name === place.name;
          return (
            <button
              key={name}
              type="button"
              aria-current={isOpen ? "page" : undefined}
              // The open one keeps its panel. Another opens its first.
              onClick={() => !isOpen && setOpen(inside[0])}
              className={cn(
                "relative flex h-12 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 text-2xs text-muted-foreground outline-none focus-visible:inset-ring-2 focus-visible:inset-ring-ring",
                isOpen && "font-semibold text-primary",
              )}
            >
              {isOpen && (
                <span aria-hidden className="absolute inset-x-0 top-0 border-t-2 border-primary" />
              )}
              <Icon aria-hidden className="size-5" />
              <span>{name}</span>
              {name === "More" && (
                <span className="absolute top-0.5 right-2">
                  <UnreadAlerts />
                </span>
              )}
            </button>
          );
        })}
      </nav>
    </div>
  );
}
