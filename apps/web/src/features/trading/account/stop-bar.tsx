import { OctagonXIcon } from "lucide-react";

import { useAccount } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot } from "@/api/types";
import { cn } from "@/lib/utils";

import { OnlySells } from "./only-sells";

/** What a state other than active means for the next order. Null while everything is allowed. */
export function limitedState({
  trading_state: state,
}: Pick<AccountSnapshot, "trading_state">): { title: string; effect: string } | null {
  if (state === "ACTIVE") return null;
  return state === "HALTED"
    ? { title: "Trading is stopped", effect: "New paper orders are refused." }
    : { title: "Only sells are allowed", effect: "New buys are refused." };
}

/** A reason as someone typed it, ended so that another sentence can follow. */
export const asSentence = (reason: string): string =>
  /[.!?]$/.test(reason.trim()) ? reason.trim() : `${reason.trim()}.`;

/** A bar over the full width while trading is stopped or limited, so no tab can hide it. */
export function StopBar() {
  const { data: account } = useAccount();
  const mayNotAllow = useRefusal("admin", "Allowing trading again");
  const limited = account && limitedState(account);
  if (!limited) return null;
  const halted = account.trading_state === "HALTED";
  return (
    <div
      role="status"
      aria-label="Trading state"
      className={cn(
        "flex min-h-7 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1 text-xs",
        halted
          ? "bg-destructive text-destructive-foreground"
          : "border-destructive bg-destructive-fill/60",
      )}
    >
      <OctagonXIcon aria-hidden className={cn("size-3.5", !halted && "text-destructive")} />
      <strong className={cn("font-semibold", !halted && "text-destructive")}>
        {limited.title}
      </strong>
      <span>
        {asSentence(account.trading_state_reason ?? "No reason was given")} {limited.effect}
      </span>
      <span className="ml-auto flex items-center gap-3">
        {/* On a phone the button is just above this bar, and the words cost a line. */}
        <span className={cn(!mayNotAllow && "max-sm:sr-only")}>
          {mayNotAllow
            ? "An admin can allow trading again."
            : 'Use "Allow trading again" at the top to go on.'}
        </span>
        {halted && (
          <span className="text-foreground">
            <OnlySells />
          </span>
        )}
      </span>
    </div>
  );
}
