import { lazy, memo, Suspense, type ComponentType } from "react";

import { ErrorBoundary } from "@/components/error-boundary";
import { LoadingState } from "@/components/panel-states";
import { AlertsPanel } from "@/features/alerts";
import { ChatPanel } from "@/features/chat";
import { IntegrationView } from "@/features/integrations";
import { integrationPanel, type IntegrationTab } from "@/features/integrations/panels";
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
const LeadsPanel = lazy(async () => ({ default: (await import("@/features/leads")).LeadsPanel }));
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
  leads: { title: "Leads", Panel: LeadsPanel },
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

type OwnPanel = keyof typeof PANELS;
export type PanelId = OwnPanel | IntegrationTab;

const isOwn = (id: string): id is OwnPanel => Object.hasOwn(PANELS, id);

export const panelTitle = (id: PanelId): string =>
  isOwn(id) ? PANELS[id].title : (integrationPanel(id)?.title ?? id);

export const isPanelId = (id: string): id is PanelId =>
  isOwn(id) || integrationPanel(id) !== undefined;

/** One panel, loaded when needed and fenced off so its crash stays its own. */
export function PanelView({ id }: { id: PanelId }) {
  const title = panelTitle(id);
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
  if (!isOwn(id)) return <IntegrationView tab={id} />;
  const { Panel } = PANELS[id];
  return <Panel />;
});
