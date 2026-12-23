import { useMemo } from "react";

import { useInstruments } from "@/api/queries";
import type { WorldEvent } from "@/api/types";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { CATEGORY_LABELS, SEVERITY_LABELS } from "./event-text";
import { isScope, sectorOf, useNewsSettings } from "./settings";

export type Category = WorldEvent["category"] | "all";
export type Severity = WorldEvent["severity"] | "all";

const isCategory = (value: string): value is Category =>
  value === "all" || Object.hasOwn(CATEGORY_LABELS, value);
const isSeverity = (value: string): value is Severity =>
  value === "all" || Object.hasOwn(SEVERITY_LABELS, value);

interface NewsFiltersProps {
  category: Category;
  onCategory: (category: Category) => void;
  severity: Severity;
  onSeverity: (severity: Severity) => void;
}

export function NewsFilters({ category, onCategory, severity, onSeverity }: NewsFiltersProps) {
  return (
    <div className="flex min-h-8 shrink-0 divide-x overflow-x-auto border-b">
      <StockFilter />
      <Select value={category} onValueChange={(value) => isCategory(value) && onCategory(value)}>
        <FilterTrigger label="Category" />
        <SelectContent position="popper">
          <SelectItem value="all">All categories</SelectItem>
          <Options labels={CATEGORY_LABELS} />
        </SelectContent>
      </Select>
      <Select value={severity} onValueChange={(value) => isSeverity(value) && onSeverity(value)}>
        <FilterTrigger label="Severity" />
        <SelectContent position="popper">
          <SelectItem value="all">Any severity</SelectItem>
          <Options labels={SEVERITY_LABELS} />
        </SelectContent>
      </Select>
    </div>
  );
}

function StockFilter() {
  const { stocks, setStocks } = useNewsSettings();
  const { data } = useInstruments();
  const chosen = sectorOf(stocks);
  // The chosen one stays in the list when the market data no longer has it, so that it shows.
  const sectors = useMemo(() => {
    const names = new Set(data?.instruments.map(({ sector }) => sector).filter(Boolean));
    if (chosen) names.add(chosen);
    return [...names].sort((a, b) => a.localeCompare(b));
  }, [data, chosen]);
  return (
    <Select value={stocks} onValueChange={(value) => isScope(value) && setStocks(value)}>
      <FilterTrigger label="Stocks" />
      <SelectContent position="popper">
        <SelectItem value="all">All stocks</SelectItem>
        <SelectItem value="mine">My stocks</SelectItem>
        {sectors.length > 0 && (
          <SelectGroup>
            <SelectLabel>Sector</SelectLabel>
            {sectors.map((sector) => (
              <SelectItem key={sector} value={`sector:${sector}`}>
                {sector}
              </SelectItem>
            ))}
          </SelectGroup>
        )}
      </SelectContent>
    </Select>
  );
}

const Options = ({ labels }: { labels: Record<string, string> }) =>
  Object.entries(labels).map(([value, label]) => (
    <SelectItem key={value} value={value}>
      {label}
    </SelectItem>
  ));

function FilterTrigger({ label }: { label: string }) {
  return (
    <SelectTrigger
      size="sm"
      aria-label={label}
      className="min-w-0 rounded-none border-0 px-2.5 text-xs shadow-none focus-visible:ring-0 focus-visible:inset-ring-2 focus-visible:inset-ring-ring data-[size=sm]:h-auto dark:bg-transparent"
    >
      <SelectValue />
    </SelectTrigger>
  );
}
