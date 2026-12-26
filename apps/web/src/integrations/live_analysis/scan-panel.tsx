import { IndianOnly } from "@/components/indian-only";
import { useReadingScan } from "@/api/analysis-queries";
import { PATTERN_WAYS, TRENDS, type Scan } from "@/api/http/analysis-shapes";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { TREND_WORDS } from "@/features/predictions/words";
import { formatDate, formatQuantity, formatTime } from "@/lib/format";
import { isIndian, labelOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { ScanTable } from "./scan-table";
import { StockReading } from "./stock-reading";
import { LONGEST_TEXT, useScanParams, VIEWS } from "./url-params";

/** Every stock by its technical reading, and the reading of the selected one in full. */
export default function ScanPanel() {
  const [{ view }, setParams] = useScanParams();
  const symbol = usePreferences((state) => state.symbol);
  const titles = { scan: "All stocks", stock: labelOf(symbol) };
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Technical scan"
        value={view}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const next = VIEWS.find((id) => id === value);
          if (next) void setParams({ view: next });
        }}
        className="w-full shrink-0 justify-start border-b px-1.5 py-0.5"
      >
        {VIEWS.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {titles[id]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      {view === "scan" ? (
        <ScanView />
      ) : isIndian(symbol) ? (
        <StockReading key={symbol} symbol={symbol} />
      ) : (
        <IndianOnly symbol={symbol} what="technical reading" />
      )}
    </div>
  );
}

const PATTERN_WORDS = {
  bullish: "Up pattern",
  bearish: "Down pattern",
  neutral: "Neutral pattern",
};

function ScanView() {
  const [params, setParams] = useScanParams();
  const { view: _, ...query } = params;
  const found = useReadingScan(query);
  const { data, error, refetch, hasNextPage, isFetchingNextPage, fetchNextPage } = found;
  const newest = data?.pages.at(-1);
  if (!data || !newest) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the technical scan" rows={10} />;
  }
  // Prices move between two pages, so a stock can be on both. The first one stands.
  const rows = [
    ...new Map(
      data.pages
        .flatMap((page) => page.rows)
        .toReversed()
        .map((row) => [row.instrument, row]),
    ).values(),
  ].toReversed();
  const clear = () => void setParams({ text: null, sector: null, trend: null, pattern: null });
  return (
    <>
      <div className="flex shrink-0 flex-wrap gap-1.5 border-b px-2 py-1.5">
        <Input
          type="search"
          aria-label="Find a stock"
          placeholder="Symbol or company"
          maxLength={LONGEST_TEXT}
          value={params.text}
          onChange={(event) => void setParams({ text: event.target.value || null })}
          className="h-7 min-w-32 flex-1"
        />
        <Choice
          label="Trend"
          all="Any trend"
          options={TRENDS}
          words={(trend) => TREND_WORDS[trend]}
          value={params.trend}
          onChange={(trend) => void setParams({ trend })}
        />
        <Choice
          label="Candlestick pattern"
          all="Any pattern"
          options={PATTERN_WAYS}
          words={(way) => PATTERN_WORDS[way]}
          value={params.pattern}
          onChange={(pattern) => void setParams({ pattern })}
        />
        <Choice
          label="Sector"
          all="All sectors"
          options={newest.sectors}
          words={(sector) => sector}
          value={params.sector}
          onChange={(sector) => void setParams({ sector })}
        />
      </div>
      <Status scan={newest} />
      {error && (
        <p role="alert" className="border-b px-3 py-1 text-xs text-destructive">
          The list could not be refreshed. This is the last one that came.
        </p>
      )}
      {rows.length ? (
        <ScanTable
          rows={rows}
          total={newest.total}
          sort={params.sort}
          descending={params.descending}
          onSort={(sort, descending) => void setParams({ sort, descending })}
          onEnd={() => {
            if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
          }}
        />
      ) : (
        <div className="min-h-0 flex-1">
          {newest.read ? (
            <EmptyState
              title="No stock fits these filters"
              action={
                <Button size="sm" variant="outline" onClick={clear}>
                  Clear filters
                </Button>
              }
            />
          ) : (
            <EmptyState title={newest.loading ? "Reading the price history" : "No readings yet"}>
              {newest.loading
                ? "The first look after a start takes a moment."
                : "A reading needs price history. Load daily prices first."}
            </EmptyState>
          )}
        </div>
      )}
      <div className="flex shrink-0 items-center gap-2 border-t py-0.5 pr-1 pl-3 text-xs text-muted-foreground">
        <p className="min-w-0 flex-1 py-0.5">
          Score by fixed rules, version {newest.score_version}
          {newest.score_tested ? "" : ", not tested yet"}. It describes past prices. Not a forecast
          and not advice.
        </p>
        <Button size="xs" variant="ghost" onClick={() => void refetch()}>
          Refresh
        </Button>
      </div>
    </>
  );
}

function Status({ scan }: { scan: Scan }) {
  const { total, read, stocks, loading, live, price_time, session, synthetic } = scan;
  return (
    <div className="flex min-h-7 shrink-0 flex-wrap items-center gap-x-2 border-b px-3 py-0.5 text-xs">
      <span role="status" className="font-medium">
        {formatQuantity(total)} of {formatQuantity(read)} fit
      </span>
      <span className="text-muted-foreground">
        {live && price_time
          ? `Prices of ${formatTime(price_time, { zoneName: true })}`
          : session && `Close of ${formatDate(session)}`}
        {read < stocks &&
          `. ${formatQuantity(stocks - read)} ${loading ? "still loading" : "have too little history"}`}
      </span>
      {synthetic && <SampleBadge />}
    </div>
  );
}

const ALL = "all";

/** One of the options, or null for all of them. */
function Choice<T extends string>({
  label,
  all,
  options,
  words,
  value,
  onChange,
}: {
  label: string;
  all: string;
  options: readonly T[];
  words: (option: T) => string;
  value: T | null;
  onChange: (value: T | null) => void;
}) {
  return (
    <Select
      value={value ?? ALL}
      onValueChange={(next) => onChange(options.find((option) => option === next) ?? null)}
    >
      <SelectTrigger size="sm" aria-label={label} className="data-[size=sm]:h-7">
        <SelectValue />
      </SelectTrigger>
      <SelectContent position="popper" align="end">
        <SelectItem value={ALL}>{all}</SelectItem>
        {options.map((option) => (
          <SelectItem key={option} value={option}>
            {words(option)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
