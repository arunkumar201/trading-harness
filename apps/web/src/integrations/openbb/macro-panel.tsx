import { useQuery } from "@tanstack/react-query";
import { useQueryState } from "nuqs";

import { useApi } from "@/api/context";
import type { MacroSeries } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatDate } from "@/lib/format";

import { formatValue } from "./format";
import { Notice } from "./notice";
import { SeriesDetail } from "./series-detail";
import { Sparkline } from "./sparkline";
import { GROUP_PARAM, GROUPS, SERIES_PARAM, type GroupChoice } from "./url-params";

const GROUP_LABELS: Record<GroupChoice, string> = {
  all: "All",
  rates: "US rates",
  commodities: "Oil and gas",
  currency: "Currency",
  inflation: "US prices",
  india: "India",
};

/** World and India figures that move Indian stocks. A series opens with its past and those stocks. */
export default function MacroPanel() {
  const api = useApi();
  const [group, setGroup] = useQueryState("openbb_group", GROUP_PARAM);
  const [open, setOpen] = useQueryState("openbb_series", SERIES_PARAM);
  const { data, error, isRefetchError, refetch } = useQuery({
    queryKey: ["macro", "list"],
    queryFn: ({ signal }) => api.getMacroSeries({ signal }),
    refetchInterval: 5 * 60_000,
  });
  if (open) {
    return <SeriesDetail id={open} onClose={() => void setOpen(null)} />;
  }
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading macro series" />;
  }
  const groups = GROUPS.filter(
    (one) => one === "all" || data.series.some((series) => series.group === one),
  );
  const shown = data.series.filter((series) => group === "all" || series.group === group);
  return (
    <section aria-label="Macro series" className="@container flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Kind of series"
        value={group}
        onValueChange={(value) => {
          const next = GROUPS.find((one) => one === value);
          if (next) void setGroup(next);
        }}
        className="w-full shrink-0 flex-wrap justify-start border-b px-1.5 py-0.5"
      >
        {groups.map((one) => (
          <ToggleGroupItem
            key={one}
            value={one}
            className="h-7 px-1.5 text-xs text-muted-foreground"
          >
            {GROUP_LABELS[one]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      {isRefetchError && (
        <p role="alert" className="border-b px-3 py-1 text-xs">
          The last refresh failed, so these may be old.
        </p>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {shown.length ? (
          <SeriesTable series={shown} onOpen={(id) => void setOpen(id)} />
        ) : (
          <EmptyState title="No series of this kind is collected">
            Whoever runs this server picks them in the settings of the integration.
          </EmptyState>
        )}
        <Notice meta={data.meta} />
      </div>
    </section>
  );
}

function SeriesTable({ series, onOpen }: { series: MacroSeries[]; onOpen: (id: string) => void }) {
  return (
    <table className="data-table">
      <caption className="sr-only">Macro series and the newest value of each</caption>
      <thead>
        <tr>
          <th scope="col">Series</th>
          <th scope="col" className="text-right!">
            Value
          </th>
          <th scope="col" className="text-right!">
            Change
          </th>
          <th scope="col" className="hidden @lg:table-cell">
            Lately
          </th>
          <th scope="col" className="hidden @md:table-cell">
            Date
          </th>
        </tr>
      </thead>
      <tbody>
        {series.map(({ id, title, unit, value, previous, recent, day, old, owner }) => (
          <tr key={id}>
            <th scope="row" className="static! font-normal whitespace-normal!">
              <button
                type="button"
                className="rounded-sm text-left font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => onOpen(id)}
              >
                {title}
              </button>
              <span className="block text-xs text-muted-foreground">{owner}</span>
              <span className="block text-xs text-muted-foreground @md:hidden">
                {dateWords(day, old)}
              </span>
            </th>
            <td className="text-right tabular-nums">
              {value === null ? "No value yet" : formatValue(value)}
              {value !== null && (
                <span className="block text-xs text-muted-foreground">{unit}</span>
              )}
            </td>
            {/* No green or red: a rise is good for one stock and bad for another. */}
            <td className="text-right tabular-nums">{changeWords(value, previous)}</td>
            <td className="hidden @lg:table-cell">
              <Sparkline values={recent} />
            </td>
            <td className="hidden text-muted-foreground @md:table-cell">{dateWords(day, old)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const dateWords = (day: string | null, old: boolean): string =>
  day === null ? "Waiting for the first collection" : `${formatDate(day)}${old ? " (old)" : ""}`;

function changeWords(value: number | null, previous: number | null): string {
  if (value === null || previous === null) return "–";
  const change = value - previous;
  return `${change > 0 ? "+" : change < 0 ? "−" : ""}${formatValue(Math.abs(change))}`;
}
