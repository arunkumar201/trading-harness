import { useQuery } from "@tanstack/react-query";
import { LineStyle } from "lightweight-charts";
import { ArrowLeftIcon } from "lucide-react";
import { useQueryState } from "nuqs";
import { useMemo } from "react";

import { useApi } from "@/api/context";
import type { MacroDetail, MacroLink } from "@/api/types";
import { LinesChart } from "@/components/lines-chart";
import { OutsideLink } from "@/components/outside-link";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatDate } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";
import { usePreferences } from "@/workspace/preferences";

import { formatValue } from "./format";
import { Notice } from "./notice";
import { RANGE_PARAM, RANGES, type Range } from "./url-params";

const RANGE_LABELS: Record<Range, string> = {
  "90": "3 months",
  "365": "1 year",
  "1825": "5 years",
};
const LINES = [
  { key: "value", title: "Value", color: "--primary", style: LineStyle.Solid },
] as const;
const NEWEST = 12;

/** One series: its past as a chart and a table, and the stocks that a rise of it could touch. */
export function SeriesDetail({ id, onClose }: { id: string; onClose: () => void }) {
  const api = useApi();
  const [range, setRange] = useQueryState("openbb_range", RANGE_PARAM);
  const { data, error, refetch } = useQuery({
    queryKey: ["macro", "one", id, range],
    queryFn: ({ signal }) => api.getMacroDetail(id, Number(range), { signal }),
    placeholderData: (old) => (old?.series.id === id ? old : undefined),
  });
  return (
    <section
      aria-label={data?.series.title ?? "Macro series"}
      className="@container flex h-full min-h-0 flex-col"
    >
      <div className="flex shrink-0 flex-wrap items-center gap-x-2 border-b px-1.5 py-0.5">
        <Button size="sm" variant="ghost" onClick={onClose}>
          <ArrowLeftIcon aria-hidden />
          All series
        </Button>
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="How far back"
          value={range}
          onValueChange={(value) => {
            const next = RANGES.find((one) => one === value);
            if (next) void setRange(next);
          }}
          className="ml-auto"
        >
          {RANGES.map((one) => (
            <ToggleGroupItem
              key={one}
              value={one}
              className="h-7 px-1.5 text-xs text-muted-foreground"
            >
              {RANGE_LABELS[one]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {data ? (
          <Body detail={data} />
        ) : error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : (
          <LoadingState label="Loading the series" />
        )}
      </div>
    </section>
  );
}

function Body({ detail: { series, points, corrected, links, meta } }: { detail: MacroDetail }) {
  const newest = useMemo(() => points.slice(-NEWEST).toReversed(), [points]);
  return (
    <>
      <header className="px-3 pt-2">
        <h3 className="font-medium">{series.title}</h3>
        <p className="text-xs text-muted-foreground">
          {series.unit}, {series.every === "day" ? "daily" : "monthly"}. {series.owner}.
        </p>
      </header>
      {points.length > 1 ? (
        <LinesChart
          label={`${series.title} over time`}
          lines={LINES}
          points={points}
          onAxis={formatValue}
          inLegend={formatValue}
          className="h-44"
        />
      ) : (
        <p className="px-3 py-4 text-muted-foreground">No values for these days yet.</p>
      )}
      <Links links={links} title={series.title} />
      {newest.length > 0 && (
        <table className="data-table">
          <caption className="px-3 py-1 text-left text-xs text-muted-foreground">
            The newest values
          </caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col" className="text-right!">
                {series.unit}
              </th>
            </tr>
          </thead>
          <tbody>
            {newest.map(({ date, value }) => (
              <tr key={date}>
                <th scope="row" className="static! font-normal">
                  {formatDate(date)}
                </th>
                <td className="text-right tabular-nums">{formatValue(value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {corrected > 0 && (
        <p className="px-3 pt-2 text-xs text-muted-foreground">
          {corrected} of these values were corrected after they first came out.
        </p>
      )}
      <Notice meta={meta} />
    </>
  );
}

const WAYS: Record<MacroLink["when_up"], string> = {
  up: "Could gain",
  down: "Could lose",
  unclear: "Could go either way",
};

function Links({ links, title }: { links: MacroLink[]; title: string }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  if (!links.length) return null;
  return (
    <section aria-label="Stocks it bears on" className="border-y px-3 py-2">
      <h4 className="font-medium">When this rises</h4>
      <p className="text-xs text-muted-foreground">
        Hand-written rules about {title}, not forecasts.
      </p>
      <ul className="mt-1 flex flex-col gap-1 text-xs">
        {links.map(({ symbol, sector, when_up: way, strength, reason, source_url: source }) => (
          <li key={`${symbol ?? sector}:${reason}`} className="wrap-anywhere">
            {symbol ? (
              <button
                type="button"
                title="Open on the chart"
                onClick={() => setSymbol(symbol)}
                className="rounded-xs font-medium underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
              >
                <SymbolName symbol={symbol} />
              </button>
            ) : (
              <span className="font-medium">
                {sector === "market" ? "The whole market" : `${sector ?? ""} stocks`}
              </span>
            )}{" "}
            {WAYS[way]} ({strength} link): {reason}.{" "}
            <OutsideLink href={safeUrl(source)}>Source</OutsideLink>
          </li>
        ))}
      </ul>
    </section>
  );
}
