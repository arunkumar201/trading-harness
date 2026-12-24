import { useQueryState } from "nuqs";
import { lazy, Suspense, type ReactNode } from "react";

import { LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { RiskPanel } from "@/features/risk";

import { OnlySells } from "../account/only-sells";
import { PORTFOLIO_PARAM, PORTFOLIO_VIEWS, type PortfolioView } from "../url-params";
import { Holdings } from "./holdings";
import { HoldingsExport } from "./holdings-export";

// Its chart library is the largest part of the bundle.
const PerformancePanel = lazy(async () => ({
  default: (await import("@/features/performance")).PerformancePanel,
}));

const VIEWS: Record<PortfolioView, { label: string; content: ReactNode }> = {
  holdings: { label: "Holdings", content: <Holdings /> },
  performance: { label: "Performance", content: <PerformancePanel /> },
  limits: { label: "Limits", content: <RiskPanel actions={<OnlySells />} /> },
};

/** The paper portfolio: what is held, how it did, and how much of each limit it uses. */
export function PositionsPanel() {
  const [open, setOpen] = useQueryState("portfolio", PORTFOLIO_PARAM);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b px-1.5 py-0.5">
        <ToggleGroup
          type="single"
          size="sm"
          spacing={1}
          aria-label="Portfolio view"
          value={open}
          onValueChange={(value) => {
            // Pressing the open one again gives an empty value. One is always open here.
            const view = PORTFOLIO_VIEWS.find((item) => item === value);
            if (view) void setOpen(view);
          }}
        >
          {PORTFOLIO_VIEWS.map((id) => (
            <ToggleGroupItem key={id} value={id} className="h-6 px-2 text-xs text-muted-foreground">
              {VIEWS[id].label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {/* A wide window has these in the bar at the top, and the other views have their own. */}
        {open === "holdings" && (
          <span className="flex flex-wrap items-center justify-end gap-1">
            <SamplePricesBadge className="lg:hidden" />
            <SampleBadge label="Paper money" className="lg:hidden" />
            <HoldingsExport />
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1">
        <Suspense fallback={<LoadingState label={`Loading ${VIEWS[open].label.toLowerCase()}`} />}>
          {VIEWS[open].content}
        </Suspense>
      </div>
    </div>
  );
}
