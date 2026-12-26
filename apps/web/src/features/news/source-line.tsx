import type { ReactNode } from "react";

import { SampleBadge } from "@/components/sample-badge";
import { formatDate, formatDateTime } from "@/lib/format";

import type { NewsPart } from "./use-news";

/** A plain date has no time of day, and showing one would invent it. */
const formatAsOf = (value: string): string =>
  value.includes("T") ? `${formatDateTime(value, { zoneName: true })}` : formatDate(value);

/** Where the list comes from, how old each part is and which parts are made up. */
export function SourceLine({
  parts,
  badges,
  children,
}: {
  parts: readonly NewsPart[];
  badges: readonly string[];
  children: ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-0.5 px-3 py-1 text-xs text-muted-foreground">
      {children}
      {parts.map(
        ({ id, source, asOf }) =>
          source && (
            <span key={id}>
              {source}
              {asOf && `, updated ${formatAsOf(asOf)}`}
            </span>
          ),
      )}
      {parts.some(({ isOld }) => isOld) && (
        <span role="alert">Last refresh failed. Some of these may be old or missing.</span>
      )}
      {badges.map((label) => (
        <SampleBadge key={label} label={label} />
      ))}
    </div>
  );
}
