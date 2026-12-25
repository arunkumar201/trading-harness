import { CandlestickChartIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";

export function Logo() {
  return (
    <PlaceLink
      to="/welcome"
      plain
      className="flex min-h-11 shrink-0 items-center gap-2.5 text-lg font-semibold tracking-tight"
    >
      <span className="grid size-9 place-items-center rounded-lg bg-primary text-primary-foreground">
        <CandlestickChartIcon aria-hidden className="size-5" strokeWidth={1.75} />
      </span>
      Trading harness
    </PlaceLink>
  );
}
