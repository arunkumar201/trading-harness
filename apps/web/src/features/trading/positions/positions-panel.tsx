import { useQueryState } from "nuqs";
import { lazy, Suspense, type ReactNode } from "react";

import { useAccountIsSample } from "@/api/queries";
import { ColumnPicker } from "@/components/column-picker";
import { LoadingState } from "@/components/panel-states";
import { SamplePricesBadge } from "@/components/sample-prices-badge";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { RiskPanel } from "@/features/risk";

import { OnlySells } from "../account/only-sells";
import { ResetAccount } from "../account/reset-account";
import { PORTFOLIO_PARAM, PORTFOLIO_VIEWS, type PortfolioView } from "../url-params";
import { HOLDING_COLUMNS } from "./columns";
import { Holdings } from "./holdings";
import { HoldingsExport } from "./holdings-export";

// Its chart library is the largest part of the bundle.
const PerformancePanel = lazy(async () => ({
  default: (await import("@/features/performance")).PerformancePanel,
}));

/** Functions, because a kept element would not follow a change of zone or number style. */
const VIEWS: Record<PortfolioView, { label: string; draw: () => ReactNode }> = {
  holdings: { label: "Holdings", draw: () => <Holdings /> },
  performance: { label: "Performance", draw: () => <PerformancePanel /> },
  limits: { label: "Limits", draw: () => <RiskPanel actions={<OnlySells />} /> },
};

/** The paper portfolio: what is held, how it did, and how much of each limit it uses. */
export function PositionsPanel() {
  const [open, setOpen] = useQueryState("portfolio", PORTFOLIO_PARAM);
  const saidAbove = useAccountIsSample();
  return (
    <div data-columns-of="holdings" className="flex h-full min-h-0 flex-col">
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
        {open === "holdings" && (
          <span className="flex items-center gap-1">
            {!saidAbove && <SamplePricesBadge />}
            <ColumnPicker table="holdings" columns={HOLDING_COLUMNS} />
            <HoldingsExport />
            <ResetAccount />
          </span>
        )}
      </div>
      <div className="min-h-0 flex-1">
        <Suspense fallback={<LoadingState label={`Loading ${VIEWS[open].label.toLowerCase()}`} />}>
          {VIEWS[open].draw()}
        </Suspense>
      </div>
    </div>
  );
}
