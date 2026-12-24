import { useAccount, useTradingState } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot, TradingState } from "@/api/types";
import { Button } from "@/components/ui/button";

import { ConfirmChange } from "./confirm-change";

const REASON = "Limited to sells by hand in the workspace.";
const STAYS: Record<TradingState, string> = {
  ACTIVE: "Buys and sells stay allowed.",
  HALTED: "Trading stays stopped.",
  REDUCING: "",
};
const selectState = (account: AccountSnapshot) => account.trading_state;

/**
 * Between trading and a stop: shares can be sold and nothing can be bought. Nothing to press while
 * that is so already.
 */
export function OnlySells() {
  const { data: state } = useAccount(selectState);
  const { mutateAsync, isPending } = useTradingState();
  const refusal = useRefusal("trader", "Changing what trading is allowed");
  if (!state || state === "REDUCING") return null;
  return (
    <ConfirmChange
      title="Allow only sells?"
      description={
        state === "HALTED"
          ? "Shares you hold can be sold again. Buys stay refused."
          : "New buys will be refused and waiting buys are cancelled. Shares you hold can still be sold."
      }
      words={{
        confirm: "Allow only sells",
        busy: "Changing",
        signIn: "Sign in and allow only sells",
      }}
      stays={STAYS[state]}
      cannot="You can't change this."
      notAllowed={refusal}
      isPending={isPending}
      send={() => mutateAsync({ state: "REDUCING", reason: REASON })}
    >
      <Button
        size="xs"
        variant="outline"
        // Solid, because it also stands on the coloured bar.
        className="bg-card dark:bg-card"
        disabled={refusal !== null}
        title={refusal ?? undefined}
      >
        Allow only sells
      </Button>
    </ConfirmChange>
  );
}
