import { useFeedStatus } from "@/live/hooks";

import { SampleBadge } from "./sample-badge";

/** For a panel that shows live prices: says so when no real market produced them. */
export function SamplePricesBadge({ className }: { className?: string }) {
  const synthetic = useFeedStatus((status) => status.meta?.synthetic ?? false);
  return synthetic ? <SampleBadge label="Sample prices" className={className} /> : null;
}
