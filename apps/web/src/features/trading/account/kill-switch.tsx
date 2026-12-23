import { OctagonXIcon, PlayIcon } from "lucide-react";
import { useId, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useKillSwitch } from "@/api/queries";
import { useRefusal } from "@/api/roles";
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
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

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

/** Allowing trades again asks for a sign-in from the last few minutes. */
const needsNewLogin = (error: unknown): boolean =>
  error instanceof ApiError && error.code === "fresh_login_required";

export function KillSwitch({ engaged }: { engaged: boolean }) {
  const [open, setOpen] = useState(false);
  const { mutate, isPending, error, reset } = useKillSwitch();
  // What the open question is about. The switch can turn itself on meanwhile, and the button under
  // the pointer must not turn from "Stop" into "Allow".
  const [stopping, setStopping] = useState(!engaged);
  const trigger = engaged ? ALLOW : STOP;
  const words = stopping ? STOP : ALLOW;
  const reasonId = useId();
  // Any trader can stop. Starting again is for an admin.
  const mayNotStop = useRefusal("trader", "Stopping trading");
  const mayNotAllow = useRefusal("admin", "Allowing trading again");
  const refusal = engaged ? mayNotAllow : mayNotStop;
  const look = (
    <>
      {engaged ? <PlayIcon aria-hidden /> : <OctagonXIcon aria-hidden />}
      <span className="hidden sm:inline">{trigger.action}</span>
      <span className="sm:hidden">{engaged ? "Allow" : "Stop"}</span>
    </>
  );

  if (refusal && !open) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          {/* aria-disabled and not disabled, so the keyboard can still reach the reason. */}
          <Button
            size="sm"
            variant="outline"
            aria-label={trigger.action}
            aria-disabled
            aria-describedby={reasonId}
            className="cursor-not-allowed opacity-50"
          >
            {look}
          </Button>
        </TooltipTrigger>
        <span id={reasonId} className="sr-only">
          {refusal}
        </span>
        <TooltipContent>{refusal}</TooltipContent>
      </Tooltip>
    );
  }

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (isPending) return;
        reset();
        if (next) setStopping(!engaged);
        setOpen(next);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          aria-label={trigger.action}
          className={engaged ? undefined : "border-destructive text-destructive"}
        >
          {look}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{words.title}</AlertDialogTitle>
          <AlertDialogDescription>{words.description}</AlertDialogDescription>
        </AlertDialogHeader>
        {error && (
          <p role="alert" className="text-destructive">
            {needsNewLogin(error)
              ? "Nothing was changed. Sign out and sign in again, then allow trading. This needs a recent sign-in."
              : `${errorMessage(error)} Nothing was changed as far as we know. Try again.`}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={isPending}>Go back</AlertDialogCancel>
          {/* A plain button: the dialog must stay open until the backend has answered. */}
          <Button
            disabled={isPending}
            className={
              stopping ? "bg-destructive text-background hover:bg-destructive/90" : undefined
            }
            onClick={() =>
              mutate(
                { engaged: stopping, reason: words.reason },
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
