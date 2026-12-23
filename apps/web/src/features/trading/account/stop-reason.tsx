import { type SubmitEvent, useId } from "react";

import { errorMessage } from "@/api/client";
import { useKillSwitch } from "@/api/queries";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const REASONS = [
  "Prices look wrong",
  "An order looks wrong",
  "The market moved too fast",
  "Done for now",
];
/** The most the backend takes. */
const MAX_LENGTH = 200;

/** Asks why, after trading has stopped. Closing it leaves the reason that the stop was sent with. */
export function StopReason({ onClose }: { onClose: () => void }) {
  const id = useId();
  const { mutate, isPending, error } = useKillSwitch();
  const save = (reason: string) => {
    if (reason && !isPending) mutate({ engaged: true, reason }, { onSuccess: onClose });
  };
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    save(String(new FormData(event.currentTarget).get("reason")).trim());
  };
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Trading is stopped. Why?</DialogTitle>
          <DialogDescription>
            New paper orders are refused and waiting ones are cancelled. Shares you hold stay as
            they are. Pick a reason for the log, or close this.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-2 sm:grid-cols-2">
          {REASONS.map((reason) => (
            <Button
              key={reason}
              variant="outline"
              disabled={isPending}
              onClick={() => save(reason)}
            >
              {reason}
            </Button>
          ))}
        </div>
        <form onSubmit={submit} className="grid gap-2">
          <Label htmlFor={id}>Another reason</Label>
          <div className="flex gap-2">
            <Input id={id} name="reason" maxLength={MAX_LENGTH} autoComplete="off" />
            <Button type="submit" variant="outline" disabled={isPending}>
              Save
            </Button>
          </div>
        </form>
        {error && (
          <p role="alert" className="text-destructive">
            The reason was not saved. {errorMessage(error)}
          </p>
        )}
      </DialogContent>
    </Dialog>
  );
}
