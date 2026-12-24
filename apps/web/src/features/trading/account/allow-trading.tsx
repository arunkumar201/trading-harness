import { PlayIcon } from "lucide-react";
import { useId } from "react";

import { useKillSwitch, useSession } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Session, TradingState } from "@/api/types";
import { Button } from "@/components/ui/button";

import { ConfirmChange } from "./confirm-change";

const REASON = "Allowed again by hand in the workspace.";

const STAYS: Record<Exclude<TradingState, "ACTIVE">, string> = {
  HALTED: "Trading stays stopped.",
  REDUCING: "Only sells stay allowed.",
};

/** The way back to active, which is for an admin. */
export function AllowTrading({
  state,
  reason,
}: {
  state: Exclude<TradingState, "ACTIVE">;
  reason: string | null;
}) {
  const id = useId();
  const session = useSession().data;
  const { mutateAsync, isPending } = useKillSwitch();
  const refusal = useRefusal("admin", "Allowing trading again");
  const why = reason && ` Why it is ${state === "HALTED" ? "stopped" : "limited"} now: ${reason}`;
  return (
    <>
      <ConfirmChange
        title="Allow paper trading again?"
        description={`New paper orders will be accepted. Orders that were cancelled do not come back.${why ?? ""}`}
        words={{
          confirm: "Allow trading again",
          busy: "Allowing",
          signIn: "Sign in and allow",
        }}
        stays={STAYS[state]}
        cannot="You can't allow trading again."
        // The backend decides. Knowing it here saves the person a press that can't work.
        notAllowed={session ? whyNot(session) : null}
        isPending={isPending}
        send={() => mutateAsync({ engaged: false, reason: REASON })}
      >
        <Button
          size="sm"
          variant="outline"
          aria-label="Allow trading again"
          aria-describedby={refusal ? id : undefined}
          title={refusal ?? undefined}
          // The second click of a double click on Stop lands here.
          onClick={(event) => event.detail > 1 && event.preventDefault()}
        >
          <PlayIcon aria-hidden />
          {/* While only sells are allowed, the way to a stop stands beside it and needs the room. */}
          <span className={state === "HALTED" ? "hidden xl:inline" : "hidden min-[1840px]:inline"}>
            Allow trading again
          </span>
          <span className={state === "HALTED" ? "xl:hidden" : "max-lg:hidden min-[1840px]:hidden"}>
            Allow
          </span>
        </Button>
      </ConfirmChange>
      {refusal && (
        <span id={id} className="sr-only">
          {refusal}
        </span>
      )}
    </>
  );
}

function whyNot({ role, name }: Session): string | null {
  if (!role || role === "admin") return null;
  return name
    ? `Only an admin can allow trading again. You are signed in as ${name}, a ${role}. Ask an admin to do it.`
    : `Only an admin can allow trading again. This page uses a script's token, which has the rights of a ${role}. An admin has to sign in.`;
}
