import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** One number with its name, inside a `dl`. */
export function Figure({ label, value, tone }: { label: string; value: ReactNode; tone?: string }) {
  return (
    <div className="flex flex-col justify-between gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("font-semibold", tone)}>{value}</dd>
    </div>
  );
}
