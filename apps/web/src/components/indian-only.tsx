import { labelOf } from "@/lib/instrument";

import { EmptyState } from "./panel-states";

/** In place of a panel that the backend has for Indian shares only. */
export function IndianOnly({ symbol, what }: { symbol: string; what: string }) {
  return (
    <EmptyState title={`No ${what} for ${labelOf(symbol)}`}>
      It is made for Indian shares only. Choose one to see it.
    </EmptyState>
  );
}
