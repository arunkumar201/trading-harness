import { useAccount } from "@/api/queries";

import { TradingState } from "./trading-state";

/** The trading state, the stop and the way back, for a bar that has the figures elsewhere. */
export function TradingControls() {
  const { data: account } = useAccount();
  return (
    <div className="flex items-center gap-2 whitespace-nowrap">
      <TradingState account={account} />
    </div>
  );
}
