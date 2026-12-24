import { lazy, memo, Suspense, type ComponentType } from "react";

import { ErrorBoundary } from "@/components/error-boundary";
import { LoadingState } from "@/components/panel-states";
import { AlertsPanel } from "@/features/alerts";
import { ChatPanel } from "@/features/chat";
import { MoversPanel } from "@/features/market";
import { NewsPanel } from "@/features/news";
import { ScreenerPanel } from "@/features/screener";
import { OrdersPanel, OrderTicketPanel, PositionsPanel } from "@/features/trading";
import { WatchlistPanel } from "@/features/watchlist";
import { useDisplay } from "@/lib/display";

// The chart library is the largest part of the bundle, so it loads after the first paint.
const ChartPanel = lazy(async () => ({ default: (await import("@/features/chart")).ChartPanel }));
const BacktestsPanel = lazy(async () => ({
  default: (await import("@/features/backtests")).BacktestsPanel,
}));
const ResearchPanel = lazy(async () => ({
  default: (await import("@/features/research")).ResearchPanel,
}));
const PredictionsPanel = lazy(async () => ({
  default: (await import("@/features/predictions")).PredictionsPanel,
}));
const AuditPanel = lazy(async () => ({ default: (await import("@/features/audit")).AuditPanel }));
const AdminPanel = lazy(async () => ({ default: (await import("@/features/admin")).AdminPanel }));
const DataStatusPanel = lazy(async () => ({
  default: (await import("@/features/data-status")).DataStatusPanel,
}));

const PANELS = {
  watchlist: { title: "Watchlist", Panel: WatchlistPanel },
  screener: { title: "Screener", Panel: ScreenerPanel },
  movers: { title: "Movers", Panel: MoversPanel },
  chart: { title: "Chart", Panel: ChartPanel },
  positions: { title: "Positions", Panel: PositionsPanel },
  orders: { title: "Orders", Panel: OrdersPanel },
  alerts: { title: "Alerts", Panel: AlertsPanel },
  predictions: { title: "AI view", Panel: PredictionsPanel },
  backtests: { title: "Backtests", Panel: BacktestsPanel },
  research: { title: "Research", Panel: ResearchPanel },
  news: { title: "News", Panel: NewsPanel },
  audit: { title: "Activity", Panel: AuditPanel },
  data: { title: "Data", Panel: DataStatusPanel },
  admin: { title: "Admin", Panel: AdminPanel },
  trade: { title: "Trade", Panel: OrderTicketPanel },
  chat: { title: "Chat", Panel: ChatPanel },
} satisfies Record<string, { title: string; Panel: ComponentType }>;

export type PanelId = keyof typeof PANELS;

export const panelTitle = (id: PanelId): string => PANELS[id].title;

export const isPanelId = (id: string): id is PanelId => Object.hasOwn(PANELS, id);

/** One panel, loaded when needed and fenced off so its crash stays its own. */
export function PanelView({ id }: { id: PanelId }) {
  const { title } = PANELS[id];
  return (
    <ErrorBoundary key={id} name={title}>
      <Suspense fallback={<LoadingState label={`Loading ${title.toLowerCase()}`} />}>
        <Content id={id} />
      </Suspense>
    </ErrorBoundary>
  );
}

/** Not drawn again with every change of the layout around it. */
const Content = memo(function Content({ id }: { id: PanelId }) {
  useDisplay(); // drawn again when the person chooses another zone or number style
  const { Panel } = PANELS[id];
  return <Panel />;
});
