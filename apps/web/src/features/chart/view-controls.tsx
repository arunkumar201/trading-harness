import {
  ChartCandlestickIcon,
  ChartLineIcon,
  ChartNoAxesCombinedIcon,
  ChevronDownIcon,
  RotateCcwIcon,
  type LucideIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

import { INDICATORS, useChartSettings, type ChartStyle } from "./settings";

const STYLES: readonly { id: ChartStyle; label: string; icon: LucideIcon }[] = [
  { id: "candles", label: "Candles", icon: ChartCandlestickIcon },
  { id: "line", label: "Line", icon: ChartLineIcon },
];

/** How the chart looks: candles or line, which indicators, and back to the default view. */
export function ViewControls({ onReset }: { onReset: () => void }) {
  return (
    <div className="flex items-center gap-1">
      <StyleToggle />
      <IndicatorMenu />
      <Tooltip>
        <TooltipTrigger asChild>
          <Button variant="ghost" size="icon-sm" className="size-7" onClick={onReset}>
            <RotateCcwIcon aria-hidden />
            <span className="sr-only">Reset zoom</span>
          </Button>
        </TooltipTrigger>
        <TooltipContent>Reset zoom</TooltipContent>
      </Tooltip>
    </div>
  );
}

function StyleToggle() {
  const style = useChartSettings((state) => state.style);
  const setStyle = useChartSettings((state) => state.setStyle);
  return (
    <ToggleGroup
      type="single"
      size="sm"
      aria-label="Chart style"
      value={style}
      onValueChange={(value) => {
        const next = STYLES.find((item) => item.id === value);
        if (next) setStyle(next.id);
      }}
    >
      {STYLES.map(({ id, label, icon: Icon }) => (
        <ToggleGroupItem
          key={id}
          value={id}
          aria-label={label}
          title={label}
          className="h-7 px-1.5"
        >
          <Icon aria-hidden />
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

function IndicatorMenu() {
  const indicators = useChartSettings((state) => state.indicators);
  const setIndicator = useChartSettings((state) => state.setIndicator);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="sm" className="h-7 gap-1 px-1.5 text-xs has-[>svg]:px-1.5">
          <span className="@max-md:sr-only">Indicators</span>
          <ChartNoAxesCombinedIcon aria-hidden className="size-4 @md:hidden" />
          <ChevronDownIcon aria-hidden className="size-3" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        {INDICATORS.map(({ id, label }) => (
          <DropdownMenuCheckboxItem
            key={id}
            checked={indicators[id]}
            onCheckedChange={(on) => setIndicator(id, on)}
            // The menu stays open, so several can be changed in one go.
            onSelect={(event) => event.preventDefault()}
          >
            {label}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
