import { PanelRightOpenIcon } from "lucide-react";

import { useAccount, useInstruments, useListings } from "@/api/queries";
import { TIMEFRAMES, type AccountSnapshot, type Side, type Timeframe } from "@/api/types";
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
import { cn } from "@/lib/utils";
import { openDrawer } from "@/workspace/drawer-store";
import { useIntents, usePreferences } from "@/workspace/preferences";
import { SectionMenu } from "@/workspace/section-menu";
import { useMediaQuery } from "@/workspace/use-media-query";

import type { Drawing } from "./drawings/drawing";
import { DrawingsMenu } from "./drawings/drawings-menu";
import { ViewControls } from "./view-controls";
import { TIMEFRAME_LABEL, TIMEFRAME_NAME } from "./time";

const selectSynthetic = (account: AccountSnapshot) => account.synthetic;

interface ChartHeaderProps {
  symbol: string;
  timeframe: Timeframe;
  synthetic: boolean;
  onReset: () => void;
  canShow: (drawing: Drawing) => boolean;
}

export function ChartHeader({ symbol, timeframe, synthetic, onReset, canShow }: ChartHeaderProps) {
  const wide = useMediaQuery("(min-width: 1024px)");
  const instruments = useInstruments().data?.instruments;
  const priced = instruments?.find((item) => item.symbol === symbol);
  // A share without a price has its name in the list of every share only.
  const listed = useListings(instruments && !priced ? [symbol] : []).data?.listings[0];
  const name = priced?.name ?? listed?.name;

  // The bar at the top already says it when everything is a sample.
  const alone = useAccount(selectSynthetic).data === false;

  return (
    <header className="@container shrink-0 border-b bg-card/60">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-1.5">
        <div className="min-w-0 @max-3xl:flex-1">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <h2 className="text-base font-semibold tracking-tight">
              <SymbolName symbol={symbol} />
            </h2>
            {name && (
              <span className="hidden max-w-56 truncate text-xs text-muted-foreground @xl:inline @3xl:hidden @5xl:inline">
                {name}
              </span>
            )}
            <LivePrice symbol={symbol} className="font-mono text-xl font-semibold tabular-nums" />
            <span className="flex items-center gap-1.5 font-mono text-xs tabular-nums">
              {/* The legend on the chart has it too, and a mark such as Stale needs the room. */}
              <LiveChange symbol={symbol} className="@3xl:@max-5xl:hidden" />
              <LiveChangePct symbol={symbol} />
            </span>
            <PriceMarks symbol={symbol} className="self-center" />
            {synthetic && (
              <SampleBadge label="Sample" className={cn("self-center", !alone && "hidden")} />
            )}
          </div>
          <CloseNote symbol={symbol} className="block" />
        </div>
        <div className="ml-auto flex items-center gap-1.5 @3xl:order-last">
          <TradeButton symbol={symbol} side="BUY" />
          <TradeButton symbol={symbol} side="SELL" />
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label={`Inspect ${labelOf(symbol)} details`}
            title="Inspect stock details"
            onClick={() => openDrawer("symbol", symbol)}
          >
            <PanelRightOpenIcon aria-hidden />
          </Button>
          {wide && <SectionMenu id="chart" />}
        </div>
        {/* A line of their own where they would squeeze the price. */}
        <div className="flex w-full flex-wrap items-center gap-x-1.5 gap-y-1 @md:gap-x-2 @3xl:w-auto @3xl:flex-1">
          <TimeframeToggle timeframe={timeframe} />
          <ViewControls onReset={onReset} />
          <DrawingsMenu symbol={symbol} canShow={canShow} />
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
          className="h-7 min-w-7 px-1.5 font-mono text-xs text-muted-foreground"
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
      className={cn(
        "h-7 font-medium",
        buy
          ? "border-up/35 bg-up-fill/70 text-up hover:bg-up-fill"
          : "border-down/35 bg-down-fill/70 text-down hover:bg-down-fill",
      )}
      onClick={() => openTicket({ symbol, side })}
    >
      {label}
    </Button>
  );
}
