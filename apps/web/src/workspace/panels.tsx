import { lazy, Suspense, type ReactNode } from "react";

import { ErrorBoundary } from "@/components/error-boundary";
import { LoadingState } from "@/components/panel-states";
import { AlertsPanel } from "@/features/alerts";
import { ChatPanel } from "@/features/chat";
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
const PerformancePanel = lazy(async () => ({
  default: (await import("@/features/performance")).PerformancePanel,
}));
const RiskPanel = lazy(async () => ({ default: (await import("@/features/risk")).RiskPanel }));
const AuditPanel = lazy(async () => ({ default: (await import("@/features/audit")).AuditPanel }));
const AdminPanel = lazy(async () => ({ default: (await import("@/features/admin")).AdminPanel }));
const DataStatusPanel = lazy(async () => ({
  default: (await import("@/features/data-status")).DataStatusPanel,
}));

const PANELS = {
  watchlist: { title: "Watchlist", content: <WatchlistPanel /> },
  screener: { title: "Screener", content: <ScreenerPanel /> },
  chart: { title: "Chart", content: <ChartPanel /> },
  positions: { title: "Positions", content: <PositionsPanel /> },
  performance: { title: "Performance", content: <PerformancePanel /> },
  orders: { title: "Orders", content: <OrdersPanel /> },
  risk: { title: "Risk", content: <RiskPanel /> },
  alerts: { title: "Alerts", content: <AlertsPanel /> },
  predictions: { title: "Predictions", content: <PredictionsPanel /> },
  backtests: { title: "Backtests", content: <BacktestsPanel /> },
  research: { title: "Research", content: <ResearchPanel /> },
  news: { title: "News", content: <NewsPanel /> },
  audit: { title: "Audit", content: <AuditPanel /> },
  data: { title: "Data", content: <DataStatusPanel /> },
  admin: { title: "Admin", content: <AdminPanel /> },
  trade: { title: "Trade", content: <OrderTicketPanel /> },
  chat: { title: "Chat", content: <ChatPanel /> },
} satisfies Record<string, { title: string; content: ReactNode }>;

export type PanelId = keyof typeof PANELS;

export const panelTitle = (id: PanelId): string => PANELS[id].title;

export const isPanelId = (id: string): id is PanelId => Object.hasOwn(PANELS, id);

/** One panel, loaded when needed and fenced off so its crash stays its own. */
export function PanelView({ id }: { id: PanelId }) {
  const { title, content } = PANELS[id];
  return (
    <ErrorBoundary key={id} name={title}>
      <Suspense fallback={<LoadingState label={`Loading ${title.toLowerCase()}`} />}>
        {content}
      </Suspense>
    </ErrorBoundary>
  );
}
