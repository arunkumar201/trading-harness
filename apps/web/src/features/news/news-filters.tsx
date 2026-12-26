import { useMemo, type ReactNode } from "react";

import { useInstruments } from "@/api/queries";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { countryName } from "@/lib/format";
import { isIndian } from "@/lib/instrument";

import { CATEGORY_LABELS, COUNTRIES, SEVERITY_LABELS } from "./event-text";
import {
  isCategory,
  isSeverity,
  isStockFilter,
  sectorOf,
  type Category,
  type Severity,
  type StockFilter,
} from "./url-params";

/** The kinds of a headline. Null means all of them. */
export function HeadlineFilters({
  category,
  onCategory,
  severity,
  onSeverity,
  country,
  onCountry,
}: {
  category: Category | null;
  onCategory: (category: Category | null) => void;
  severity: Severity | null;
  onSeverity: (severity: Severity | null) => void;
  country: string | null;
  onCountry: (country: string | null) => void;
}) {
  // The one of the address stays in the list, also when it is none of ours.
  const countries = [...new Set<string>([...COUNTRIES, ...(country ? [country] : [])])];
  return (
    <>
      <Filter
        label="Country"
        value={country ?? "all"}
        onChange={(value) => onCountry(value === "all" ? null : value)}
      >
        <SelectItem value="all">All countries</SelectItem>
        <Options labels={Object.fromEntries(countries.map((one) => [one, countryName(one)]))} />
      </Filter>
      <Filter
        label="Category"
        value={category ?? "all"}
        onChange={(value) => onCategory(isCategory(value) ? value : null)}
      >
        <SelectItem value="all">All categories</SelectItem>
        <Options labels={CATEGORY_LABELS} />
      </Filter>
      <Filter
        label="Severity"
        value={severity ?? "all"}
        onChange={(value) => onSeverity(isSeverity(value) ? value : null)}
      >
        <SelectItem value="all">Any severity</SelectItem>
        <Options labels={SEVERITY_LABELS} />
      </Filter>
    </>
  );
}

export function StocksFilter({
  value,
  ticker,
  onChange,
}: {
  value: StockFilter;
  ticker: string;
  onChange: (stocks: StockFilter) => void;
}) {
  const { data } = useInstruments();
  const chosen = sectorOf(value);
  // The chosen one stays in the list when the market data no longer has it, so that it shows.
  const sectors = useMemo(() => {
    // There is no news on US shares.
    const indian = data?.instruments.filter(({ symbol }) => isIndian(symbol));
    const names = new Set(indian?.map(({ sector }) => sector).filter(Boolean));
    if (chosen) names.add(chosen);
    return [...names].sort((a, b) => a.localeCompare(b));
  }, [data, chosen]);
  return (
    <Filter
      label="Stocks"
      value={value}
      onChange={(next) => {
        if (isStockFilter(next)) onChange(next);
      }}
    >
      <SelectItem value="all">All stocks</SelectItem>
      <SelectItem value="watchlist">Watchlist</SelectItem>
      <SelectItem value="one">Only {ticker}</SelectItem>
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
    </Filter>
  );
}

const Options = ({ labels }: { labels: Record<string, string> }) =>
  Object.entries(labels).map(([value, label]) => (
    <SelectItem key={value} value={value}>
      {label}
    </SelectItem>
  ));

function Filter({
  label,
  value,
  onChange,
  children,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  children: ReactNode;
}) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger
        size="sm"
        aria-label={label}
        className="min-h-8 min-w-0 shrink-0 self-stretch rounded-none border-0 border-l border-border px-2.5 text-xs shadow-none focus-visible:ring-0 focus-visible:inset-ring-2 focus-visible:inset-ring-ring data-[size=sm]:h-auto dark:bg-transparent"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" align="end">
        {children}
      </SelectContent>
    </Select>
  );
}
