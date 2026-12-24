import type { AccountsPeriod } from "@/api/types";
import { formatDate, formatPrice } from "@/lib/format";
import { cn } from "@/lib/utils";

import { NOT_KNOWN } from "./accounts-table";

const BARS = [
  { key: "sales", title: "Sales", color: "bg-(--chart-ma-slow)" },
  { key: "net_profit", title: "Net profit", color: "bg-(--chart-ma-fast)" },
] as const;

/** Sales and profit side by side on one scale, oldest first. The table below has every figure. */
export function ResultsChart({ rows, unit }: { rows: readonly AccountsPeriod[]; unit: string }) {
  const shown = rows.toReversed();
  const values = shown.flatMap(({ results }) =>
    BARS.flatMap(({ key }) => (results?.[key] ? [Number(results[key])] : [])),
  );
  const [low, high] = [Math.min(0, ...values), Math.max(0, ...values)];
  const span = high - low;
  if (!span) return null;
  const zero = (-low / span) * 100;
  return (
    <figure aria-label={`Sales and net profit in ${unit}`} className="px-3 py-2">
      <figcaption className="flex flex-wrap items-center gap-x-4 text-xs text-muted-foreground">
        {BARS.map(({ key, title, color }) => (
          <span key={key} className="inline-flex items-center gap-1.5">
            <span aria-hidden className={cn("size-2 rounded-xs", color)} />
            {title}
          </span>
        ))}
        <span>{unit}</span>
      </figcaption>
      {/* The table says the same in words. */}
      <div aria-hidden className="mt-2 flex h-28 gap-2">
        {shown.map(({ period_end, results }) => (
          <div
            key={period_end}
            title={[
              formatDate(period_end),
              ...BARS.map(
                ({ key, title }) =>
                  `${title}: ${results?.[key] ? formatPrice(results[key]) : NOT_KNOWN}`,
              ),
            ].join("\n")}
            className="flex min-w-0 flex-1 flex-col gap-1 hover:bg-accent"
          >
            <div className="relative min-h-0 flex-1">
              <div
                className="absolute inset-x-0 border-t border-border"
                style={{ bottom: `${zero}%` }}
              />
              {BARS.map(({ key, color }, index) => {
                const figure = results?.[key];
                const place = index ? "left-1/2 ml-px" : "right-1/2 mr-px";
                // A gap would read as zero.
                if (!figure) {
                  return (
                    <span
                      key={key}
                      className={cn("absolute w-4 text-center text-2xs", place)}
                      style={{ bottom: `${zero}%` }}
                    >
                      ?
                    </span>
                  );
                }
                const value = Number(figure);
                const height = (Math.abs(value) / span) * 100;
                return (
                  <div
                    key={key}
                    className={cn(
                      "absolute w-2/5 max-w-5",
                      place,
                      color,
                      value < 0 ? "rounded-b-sm" : "rounded-t-sm",
                    )}
                    style={{ height: `${height}%`, bottom: `${value < 0 ? zero - height : zero}%` }}
                  />
                );
              })}
            </div>
            <span className="truncate text-center text-2xs text-muted-foreground">
              {formatDate(period_end).slice(-8)}
            </span>
          </div>
        ))}
      </div>
    </figure>
  );
}
