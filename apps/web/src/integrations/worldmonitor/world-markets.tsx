import { useQueryState } from "nuqs";

import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { formatDateTime, formatPercent, formatPrice, toneClass } from "@/lib/format";

import { useWorldQuotes, type WorldQuote } from "./quotes";
import { KIND_PARAM, KINDS, SORT_PARAM, SORTS, type Kind, type Sort } from "./url-params";

const KIND_LABELS: Record<Kind, string> = {
  all: "All",
  equity: "World shares",
  commodity: "Commodities",
  crypto: "Crypto",
  gulf: "Gulf",
};
const SORT_LABELS: Record<Sort, string> = {
  listed: "As listed",
  gains: "Largest gains",
  falls: "Largest falls",
};

/** Prices from outside India, to read beside the news. No order is ever priced with them. */
export default function WorldMarkets() {
  const [kind, setKind] = useQueryState("worldmonitor_kind", KIND_PARAM);
  const [sort, setSort] = useQueryState("worldmonitor_sort", SORT_PARAM);
  const { data, error, isRefetchError, refetch } = useWorldQuotes();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading world markets" />;
  }
  const { quotes, sentiment, health } = data.data;
  const shown = inOrder(
    quotes.filter(({ asset_class: is }) => kind === "all" || is === kind),
    sort,
  );
  return (
    <section aria-label="World markets" className="@container flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 border-b px-1.5 py-0.5">
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="Kind of market"
          value={kind}
          onValueChange={(value) => {
            const next = KINDS.find((one) => one === value);
            if (next) void setKind(next);
          }}
          className="flex-wrap"
        >
          {KINDS.map((one) => (
            <ToggleGroupItem
              key={one}
              value={one}
              className="h-7 px-1.5 text-xs text-muted-foreground"
            >
              {KIND_LABELS[one]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <label className="flex items-center gap-1.5 px-1.5 text-xs text-muted-foreground">
          Order
          <select
            value={sort}
            onChange={(event) =>
              void setSort(SORTS.find((one) => one === event.target.value) ?? null)
            }
            className="h-7 rounded-md border bg-background px-1.5 text-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {SORTS.map((one) => (
              <option key={one} value={one}>
                {SORT_LABELS[one]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-0.5 border-b px-3 py-1 text-xs text-muted-foreground">
        <span>{data.source}</span>
        {data.as_of && <span>As of {formatDateTime(data.as_of)}</span>}
        {data.synthetic && <SampleBadge />}
        {sentiment && (
          <span>
            Fear and greed: {Math.round(sentiment.score)} of 100
            {sentiment.label && `, ${sentiment.label}`}
          </span>
        )}
      </div>
      {(isRefetchError || health !== "ok") && (
        <p role="status" className="border-b px-3 py-1 text-xs wrap-anywhere">
          <strong className="font-medium">These prices may be old.</strong>{" "}
          {isRefetchError ? "The last refresh failed." : data.summary}{" "}
          <Button size="xs" variant="outline" onClick={() => void refetch()}>
            Try again
          </Button>
        </p>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto">
        {shown.length > 0 ? (
          <Quotes quotes={shown} showKind={kind === "all"} />
        ) : (
          <EmptyState
            title={quotes.length ? "No price of this kind" : "WorldMonitor sent no prices"}
            action={
              quotes.length > 0 && (
                <Button size="sm" variant="outline" onClick={() => void setKind(null)}>
                  Show all
                </Button>
              )
            }
          >
            {!quotes.length && "Some of its feeds need keys of their own on its server."}
          </EmptyState>
        )}
        <p className="px-3 py-2 text-xs text-muted-foreground">
          For background only. Prices are in each market&apos;s own currency, and paper orders never
          use them.
        </p>
      </div>
    </section>
  );
}

function Quotes({ quotes, showKind }: { quotes: WorldQuote[]; showKind: boolean }) {
  return (
    <table className="data-table">
      <caption className="sr-only">World market prices and how they moved today</caption>
      <thead>
        <tr>
          <th scope="col">Name</th>
          {showKind && (
            <th scope="col" className="hidden @md:table-cell">
              Kind
            </th>
          )}
          <th scope="col" className="text-right!">
            Price
          </th>
          <th scope="col" className="text-right!">
            Change
          </th>
        </tr>
      </thead>
      <tbody>
        {quotes.map(({ symbol, name, asset_class: kind, price, change_pct: change }) => (
          <tr key={`${kind}:${symbol}`}>
            <th scope="row" className="static! font-normal whitespace-normal!">
              <span className="font-medium wrap-anywhere">{name ?? symbol}</span>
              {name && <span className="ml-1.5 text-xs text-muted-foreground">{symbol}</span>}
            </th>
            {showKind && (
              <td className="hidden text-muted-foreground @md:table-cell">
                {KINDS.find((one) => one === kind) ? KIND_LABELS[kind as Kind] : kind}
              </td>
            )}
            <td className="text-right tabular-nums">{formatPrice(price)}</td>
            <td className={`text-right tabular-nums ${toneClass(change)}`}>
              {formatPercent(change, { signed: true })}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Those without a change come last. */
function inOrder(quotes: WorldQuote[], sort: Sort): WorldQuote[] {
  if (sort === "listed") return quotes;
  const side = sort === "gains" ? -1 : 1;
  const moveOf = ({ change_pct: change }: WorldQuote) =>
    change === null ? Infinity : side * change;
  return quotes.toSorted((a, b) => (moveOf(a) === moveOf(b) ? 0 : moveOf(a) - moveOf(b)));
}
