import type { ReactNode } from "react";

import { SampleBadge } from "@/components/sample-badge";
import { formatDate, formatDateTime } from "@/lib/format";

/** A plain date has no time of day, and showing one would invent it. */
const formatAsOf = (value: string): string =>
  value.includes("T") ? formatDateTime(value) : formatDate(value);

/** Where a list comes from, how old it is and which parts of it are made up. */
export function SourceLine({
  asOf,
  badges,
  refreshFailed,
  children,
}: {
  asOf: string | null;
  badges: readonly string[];
  refreshFailed: boolean;
  children: ReactNode;
}) {
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-0.5 px-3 py-1 text-xs text-muted-foreground">
      {children}
      {asOf && <span>Updated {formatAsOf(asOf)}</span>}
      {refreshFailed && <span role="alert">Last refresh failed. These may be old.</span>}
      {badges.map((label) => (
        <SampleBadge key={label} label={label} />
      ))}
    </div>
  );
}
