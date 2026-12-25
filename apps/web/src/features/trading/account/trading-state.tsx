import { OctagonXIcon } from "lucide-react";
import { useEffect, useEffectEvent, useId, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useKillSwitch } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AccountSnapshot, TradingState as State } from "@/api/types";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { STATE_WORD } from "@/lib/order-words";
import { cn } from "@/lib/utils";

import { AllowTrading } from "./allow-trading";
import { StopReason } from "./stop-reason";

const DEFAULT_REASON = "Stopped by hand in the workspace.";

/** Ctrl on every system: with ⌘ these keys belong to the browser. */
const isStopShortcut = (event: KeyboardEvent): boolean =>
  event.key === "Backspace" && event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey;

const TONE: Record<State, string> = {
  ACTIVE: "border",
  REDUCING: "border border-destructive text-destructive",
  HALTED: "bg-destructive text-background",
};

/**
 * The trading state, one press to stop, and the way back. Stopping never waits for the account:
 * without one (`undefined`) the button and the shortcut work all the same.
 */
export function TradingState({ account }: { account: AccountSnapshot | undefined }) {
  const state = account?.trading_state;
  const reason = account?.trading_state_reason ?? null;
  const { mutate, isPending, error, reset } = useKillSwitch();
  const [asking, setAsking] = useState(false);
  const halted = state === "HALTED";
  const refusalId = useId();
  // The button says it beforehand. The shortcut still asks the backend, which decides.
  const refusal = useRefusal("trader", "Stopping trading");
  // A viewer. Trying again can't help.
  const barred = error instanceof ApiError && error.status === 403;

  const stop = () => {
    if (isPending) return;
    // This page can be seconds behind, so a stop is always sent. The reason that is there stays.
    const why = (halted && reason) || DEFAULT_REASON;
    mutate({ engaged: true, reason: why }, { onSuccess: () => setAsking(!halted) });
  };

  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (!isStopShortcut(event)) return;
    event.preventDefault();
    if (!event.repeat) stop();
  });
  useEffect(() => {
    // Before anything on the page can stop the key from getting here.
    const listener = (event: KeyboardEvent) => onKeyDown(event);
    window.addEventListener("keydown", listener, { capture: true });
    return () => window.removeEventListener("keydown", listener, { capture: true });
  }, []);

  return (
    <>
      <p role="status">
        {state && (
          <span
            title={reason ?? undefined}
            className={cn(
              // As tall as the stop beside it: the two read as one control.
              "inline-flex h-8 items-center rounded-md px-2 text-xs font-semibold",
              TONE[state],
            )}
          >
            {/* A small window needs the room for the two buttons beside it. */}
            {state === "REDUCING" && (
              <span aria-hidden className="xl:hidden">
                Only sells
              </span>
            )}
            <span className="sr-only">Trading: </span>
            <span className={cn(state === "REDUCING" && "max-xl:sr-only")}>
              {STATE_WORD[state]}
            </span>
            {reason && <span className="sr-only">. {reason}</span>}
          </span>
        )}
      </p>
      {!halted && (
        <Button
          size="sm"
          variant="outline"
          aria-label="Stop trading"
          aria-keyshortcuts="Control+Shift+Backspace"
          title={refusal ?? "Stops at once: Ctrl+Shift+Backspace"}
          aria-describedby={refusal ? refusalId : undefined}
          className="border-destructive text-destructive aria-disabled:opacity-50"
          aria-disabled={isPending || refusal !== null || undefined}
          onClick={() => !refusal && stop()}
        >
          <OctagonXIcon aria-hidden className={cn(state === "REDUCING" && "max-xl:hidden")} />
          <span className="hidden xl:inline">{isPending ? "Stopping" : "Stop trading"}</span>
          <span className="xl:hidden">Stop</span>
        </Button>
      )}
      {!halted && refusal && (
        <span id={refusalId} className="sr-only">
          {refusal}
        </span>
      )}
      {state && state !== "ACTIVE" && <AllowTrading state={state} reason={reason} />}
      {/* Closes by itself when trading is allowed again meanwhile: a reason would stop it anew. */}
      {asking && halted && <StopReason onClose={() => setAsking(false)} />}
      <AlertDialog open={error !== null && !halted} onOpenChange={(open) => !open && reset()}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {barred ? "You can't stop trading" : "Trading may not be stopped"}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {barred
                ? "Trading goes on. Ask a trader or an admin to stop it."
                : "The stop got no clear yes from the server. Try again until the top bar says Halted."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <p role="alert" className="text-destructive">
            {errorMessage(error)}
          </p>
          <AlertDialogFooter>
            <AlertDialogCancel>Go back</AlertDialogCancel>
            {!barred && (
              <Button
                className="bg-destructive text-background hover:bg-destructive/90"
                onClick={stop}
              >
                Stop trading
              </Button>
            )}
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
