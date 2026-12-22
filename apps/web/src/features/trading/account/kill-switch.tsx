import { OctagonXIcon, PlayIcon } from "lucide-react";
import { useState } from "react";

import { errorMessage } from "@/api/client";
import { useKillSwitch } from "@/api/queries";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";

const STOP = {
  action: "Stop trading",
  pending: "Stopping",
  title: "Stop paper trading?",
  description:
    "This blocks new paper orders and cancels the ones that are waiting. Shares you hold stay as they are.",
  reason: "Stopped by hand in the workspace.",
};
const ALLOW = {
  action: "Allow trading again",
  pending: "Allowing",
  title: "Allow paper trading again?",
  description: "New paper orders will be accepted. Orders that were cancelled do not come back.",
  reason: "Allowed again by hand in the workspace.",
};

export function KillSwitch({ engaged }: { engaged: boolean }) {
  const [open, setOpen] = useState(false);
  const { mutate, isPending, error, reset } = useKillSwitch();
  const words = engaged ? ALLOW : STOP;

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (isPending) return;
        reset();
        setOpen(next);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          aria-label={words.action}
          className={engaged ? undefined : "border-destructive text-destructive"}
        >
          {engaged ? <PlayIcon aria-hidden /> : <OctagonXIcon aria-hidden />}
          <span className="hidden sm:inline">{words.action}</span>
          <span className="sm:hidden">{engaged ? "Allow" : "Stop"}</span>
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{words.title}</AlertDialogTitle>
          <AlertDialogDescription>{words.description}</AlertDialogDescription>
        </AlertDialogHeader>
        {error && (
          <p role="alert" className="text-destructive">
            {errorMessage(error)} Nothing was changed as far as we know. Try again.
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={isPending}>Go back</AlertDialogCancel>
          {/* A plain button: the dialog must stay open until the backend has answered. */}
          <Button
            disabled={isPending}
            className={
              engaged ? undefined : "bg-destructive text-background hover:bg-destructive/90"
            }
            onClick={() =>
              mutate(
                { engaged: !engaged, reason: words.reason },
                { onSuccess: () => setOpen(false) },
              )
            }
          >
            {isPending ? words.pending : words.action}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
