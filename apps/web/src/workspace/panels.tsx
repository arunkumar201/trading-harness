import { lazy, Suspense, type ReactNode } from "react";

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
  watchlist: { title: "Watchlist", content: <WatchlistPanel /> },
  screener: { title: "Screener", content: <ScreenerPanel /> },
  movers: { title: "Movers", content: <MoversPanel /> },
  chart: { title: "Chart", content: <ChartPanel /> },
  positions: { title: "Positions", content: <PositionsPanel /> },
  orders: { title: "Orders", content: <OrdersPanel /> },
  leads: { title: "Leads", content: <LeadsPanel /> },
  alerts: { title: "Alerts", content: <AlertsPanel /> },
  predictions: { title: "AI view", content: <PredictionsPanel /> },
  backtests: { title: "Backtests", content: <BacktestsPanel /> },
  research: { title: "Research", content: <ResearchPanel /> },
  news: { title: "News", content: <NewsPanel /> },
  audit: { title: "Activity", content: <AuditPanel /> },
  data: { title: "Data", content: <DataStatusPanel /> },
  admin: { title: "Admin", content: <AdminPanel /> },
  trade: { title: "Trade", content: <OrderTicketPanel /> },
  chat: { title: "Chat", content: <ChatPanel /> },
} satisfies Record<string, { title: string; content: ReactNode }>;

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
        {isOwn(id) ? PANELS[id].content : <IntegrationView tab={id} />}
      </Suspense>
    </ErrorBoundary>
  );
}
