import { RotateCcwIcon } from "lucide-react";
import { useId, useState } from "react";

import { useApi } from "@/api/context";
import { useMarkets, useResetAccount } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInrWhole, formatMoney } from "@/lib/format";

import { ConfirmChange } from "./confirm-change";

/** What the backend takes, in rupees. */
const LEAST = 10_000;
const MOST = 100_000_000;
const USUAL = "1000000";
/** In dollars, where the company has US shares. None at all is fine. */
const MOST_DOLLARS = 1_000_000;
const USUAL_DOLLARS = "10000";

function cashOf(text: string, least: number, most: number): string | null {
  const plain = text.trim().replaceAll(",", "");
  if (!/^\d{1,9}(\.\d{1,2})?$/.test(plain)) return null;
  return Number(plain) >= least && Number(plain) <= most ? plain : null;
}

/** Starts the practice account again with other cash. Only an admin sees it. */
export function ResetAccount() {
  const id = useId();
  const isSample = useApi().kind === "sample";
  const refusal = useRefusal("admin", "Resetting the account");
  const { mutateAsync, isPending } = useResetAccount();
  const [cash, setCash] = useState(USUAL);
  const hasDollars = useMarkets().some(({ currency }) => currency === "USD");
  const [dollars, setDollars] = useState(USUAL_DOLLARS);
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  if (isSample || refusal) return null;

  const wanted = cashOf(cash, LEAST, MOST);
  const wantedDollars = cashOf(dollars, 0, MOST_DOLLARS);
  const noCash = checked && wanted === null;
  const noDollars = checked && wantedDollars === null;
  const noReason = checked && !reason.trim();
  return (
    <ConfirmChange
      title="Reset the practice account?"
      description="Waiting orders are cancelled and all shares go, for everyone who shares this account. Profit, charges and performance start at zero. The risk limits stay, and a stop stays on. Old orders stay in Orders and in the audit log."
      words={{ confirm: "Reset account", busy: "Resetting", signIn: "Sign in and reset" }}
      stays="The account stays as it was."
      cannot="You can't reset the account."
      notAllowed={null}
      isPending={isPending}
      isReady={() => {
        setChecked(true);
        return wanted !== null && (!hasDollars || wantedDollars !== null) && reason.trim() !== "";
      }}
      send={async () => {
        const account = await mutateAsync({
          cash: wanted ?? "",
          ...(hasDollars && { dollars: wantedDollars ?? "" }),
          reason: reason.trim(),
        });
        setCash(USUAL);
        setDollars(USUAL_DOLLARS);
        setReason("");
        setChecked(false);
        return account;
      }}
      fields={
        <div className="grid gap-3">
          <div className="grid gap-1">
            <Label htmlFor={`${id}-cash`}>Starting cash, in rupees</Label>
            <Input
              id={`${id}-cash`}
              inputMode="decimal"
              autoComplete="off"
              value={cash}
              readOnly={isPending}
              onChange={(event) => setCash(event.target.value)}
              aria-invalid={noCash || undefined}
              aria-describedby={noCash ? `${id}-cash-error` : undefined}
            />
            {noCash && (
              <p id={`${id}-cash-error`} className="text-xs text-destructive">
                Enter an amount from {formatInrWhole(LEAST)} to {formatInrWhole(MOST)}.
              </p>
            )}
          </div>
          {hasDollars && (
            <div className="grid gap-1">
              <Label htmlFor={`${id}-dollars`}>Starting cash, in US dollars</Label>
              <Input
                id={`${id}-dollars`}
                inputMode="decimal"
                autoComplete="off"
                value={dollars}
                readOnly={isPending}
                onChange={(event) => setDollars(event.target.value)}
                aria-invalid={noDollars || undefined}
                aria-describedby={noDollars ? `${id}-dollars-error` : undefined}
              />
              {noDollars && (
                <p id={`${id}-dollars-error`} className="text-xs text-destructive">
                  Enter an amount from $0 to {formatMoney(MOST_DOLLARS, "USD", { whole: true })}.
                </p>
              )}
            </div>
          )}
          <div className="grid gap-1">
            <Label htmlFor={`${id}-reason`}>Reason, kept in the audit log</Label>
            <Input
              id={`${id}-reason`}
              autoComplete="off"
              maxLength={200}
              value={reason}
              readOnly={isPending}
              onChange={(event) => setReason(event.target.value)}
              aria-invalid={noReason || undefined}
              aria-describedby={noReason ? `${id}-reason-error` : undefined}
            />
            {noReason && (
              <p id={`${id}-reason-error`} className="text-xs text-destructive">
                Say why, so that others can follow it later.
              </p>
            )}
          </div>
        </div>
      }
    >
      <Button
        size="xs"
        variant="ghost"
        className="text-muted-foreground"
        title="Start the practice account again with the cash you choose"
        aria-label="Reset the practice account"
      >
        <RotateCcwIcon />
        Reset
      </Button>
    </ConfirmChange>
  );
}
