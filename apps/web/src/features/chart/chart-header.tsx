import { useInstruments } from "@/api/queries";
import { TIMEFRAMES, type Side, type Timeframe } from "@/api/types";
import {
  CloseNote,
  LiveChange,
  LiveChangePct,
  LivePrice,
  PriceMarks,
} from "@/components/live-price";
import { SampleBadge } from "@/components/sample-badge";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { labelOf } from "@/lib/instrument";
import { useIntents, usePreferences } from "@/workspace/preferences";

import type { Drawing } from "./drawings/drawing";
import { DrawingsMenu } from "./drawings/drawings-menu";
import { ViewControls } from "./view-controls";
import { TIMEFRAME_LABEL, TIMEFRAME_NAME } from "./time";

interface ChartHeaderProps {
  symbol: string;
  timeframe: Timeframe;
  synthetic: boolean;
  onReset: () => void;
  canShow: (drawing: Drawing) => boolean;
}

export function ChartHeader({ symbol, timeframe, synthetic, onReset, canShow }: ChartHeaderProps) {
  const name = useInstruments().data?.instruments.find((item) => item.symbol === symbol)?.name;

  return (
    <header className="@container shrink-0 border-b">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-2 py-1">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <h2 className="text-base font-semibold">
            <SymbolName symbol={symbol} />
          </h2>
          {name && (
            <span className="max-w-56 truncate text-muted-foreground @3xl:hidden @5xl:inline">
              {name}
            </span>
          )}
          <LivePrice symbol={symbol} className="text-base font-semibold" />
          <span className="flex gap-1.5">
            <LiveChange symbol={symbol} />
            <LiveChangePct symbol={symbol} />
          </span>
          <CloseNote symbol={symbol} />
          <PriceMarks symbol={symbol} className="self-center" />
          {synthetic && <SampleBadge label="Sample" className="self-center" />}
        </div>
        {/* The basis sends the tools to their own line instead of squeezing them beside the price. */}
        <div className="flex flex-1 basis-80 flex-wrap items-center gap-x-2 gap-y-1">
          <TimeframeToggle timeframe={timeframe} />
          <ViewControls onReset={onReset} />
          <DrawingsMenu symbol={symbol} canShow={canShow} />
          <div className="ml-auto flex gap-1">
            <TradeButton symbol={symbol} side="BUY" />
            <TradeButton symbol={symbol} side="SELL" />
          </div>
        </div>
      </div>
    </header>
  );
}

function TimeframeToggle({ timeframe }: { timeframe: Timeframe }) {
  const setTimeframe = usePreferences((state) => state.setTimeframe);
  return (
    <ToggleGroup
      type="single"
      size="sm"
      aria-label="Timeframe"
      value={timeframe}
      onValueChange={(value) => {
        // Pressing the active one again gives an empty value. One is always active here.
        const next = TIMEFRAMES.find((item) => item === value);
        if (next) setTimeframe(next);
      }}
    >
      {TIMEFRAMES.map((item) => (
        <ToggleGroupItem
          key={item}
          value={item}
          aria-label={TIMEFRAME_NAME[item]}
          className="h-7 min-w-7 px-1.5 text-xs text-muted-foreground"
        >
          {TIMEFRAME_LABEL[item]}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

function TradeButton({ symbol, side }: { symbol: string; side: Side }) {
  const openTicket = useIntents((state) => state.openTicket);
  const buy = side === "BUY";
  const label = buy ? "Buy" : "Sell";
  return (
    <Button
      variant="outline"
      size="sm"
      aria-label={`${label} ${labelOf(symbol)}`}
      className={buy ? "h-7 text-up" : "h-7 text-down"}
      onClick={() => openTicket({ symbol, side })}
    >
      {label}
    </Button>
  );
}
