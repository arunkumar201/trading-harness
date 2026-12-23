import { useQueryClient } from "@tanstack/react-query";
import { PlayIcon } from "lucide-react";
import { type SubmitEvent, useId, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useKillSwitch, useSession } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Session, TradingState } from "@/api/types";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const REASON = "Allowed again by hand in the workspace.";

const STAYS: Record<Exclude<TradingState, "ACTIVE">, string> = {
  HALTED: "Trading stays stopped.",
  REDUCING: "Only sells stay allowed.",
};

/** The way back to active, which is for an admin. It asks for the password when the sign-in is not a recent one. */
export function AllowTrading({
  state,
  reason,
}: {
  state: Exclude<TradingState, "ACTIVE">;
  reason: string | null;
}) {
  const id = useId();
  const api = useApi();
  const queries = useQueryClient();
  const session = useSession().data;
  const { mutate, isPending, reset } = useKillSwitch();
  const [open, setOpen] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const [needsPassword, setNeedsPassword] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const busy = isPending || signingIn;
  const refusal = useRefusal("admin", "Allowing trading again");
  // The backend decides. Knowing it here saves the person a press that can't work.
  const notAdmin = session ? whyNot(session) : null;
  // Trying again can't help: this caller may not do it.
  const barred = notAdmin !== null || (error instanceof ApiError && error.status === 403);

  const allow = () => {
    setError(null);
    mutate(
      { engaged: false, reason: REASON },
      {
        onSuccess: () => setOpen(false),
        onError: (failure) => {
          const stale = failure instanceof ApiError && failure.code === "fresh_login_required";
          setNeedsPassword(stale);
          setError(stale ? null : failure);
        },
      },
    );
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy || barred) return;
    if (!needsPassword) return allow();
    // Read once and cleared, so the password is kept nowhere.
    const field = event.currentTarget.elements.namedItem("password") as HTMLInputElement;
    const password = field.value;
    field.value = "";
    if (!password) return field.focus();
    setError(null);
    setSigningIn(true);
    try {
      // The same person again: without the name it would be the owner's password.
      await (session?.name ? api.signIn(password, session.name) : api.signIn(password));
    } catch (failure) {
      setError(failure);
      field.focus();
      return;
    } finally {
      setSigningIn(false);
    }
    allow();
  };

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (busy) return;
        reset();
        setError(null);
        setNeedsPassword(false);
        // The role may have changed since the page was opened.
        if (next) void queries.invalidateQueries({ queryKey: keys.session });
        setOpen(next);
      }}
    >
      <AlertDialogTrigger asChild>
        <Button
          size="sm"
          variant="outline"
          aria-label="Allow trading again"
          aria-describedby={refusal ? `${id}-refusal` : undefined}
          title={refusal ?? undefined}
          // The second click of a double click on Stop lands here.
          onClick={(event) => event.detail > 1 && event.preventDefault()}
        >
          <PlayIcon aria-hidden />
          <span className="hidden sm:inline">Allow trading again</span>
          <span className="sm:hidden">Allow</span>
        </Button>
      </AlertDialogTrigger>
      {refusal && (
        <span id={`${id}-refusal`} className="sr-only">
          {refusal}
        </span>
      )}
      <AlertDialogContent>
        <form className="contents" noValidate onSubmit={(event) => void submit(event)}>
          <AlertDialogHeader>
            <AlertDialogTitle>Allow paper trading again?</AlertDialogTitle>
            <AlertDialogDescription>
              New paper orders will be accepted. Orders that were cancelled do not come back.
              {reason && ` Why it is ${state === "HALTED" ? "stopped" : "limited"} now: ${reason}`}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {needsPassword && !barred && (
            <div className="grid gap-2">
              <p id={`${id}-hint`}>
                Your sign-in is not a recent one, and this needs one. Type{" "}
                {session?.name ? `the password of ${session.name}` : "your password"} to go on.
              </p>
              <Label htmlFor={id}>Password</Label>
              <Input
                // The person has just pressed the button that asks for it.
                // oxlint-disable-next-line jsx-a11y/no-autofocus
                autoFocus
                id={id}
                name="password"
                type="password"
                autoComplete="current-password"
                spellCheck={false}
                readOnly={busy}
                aria-describedby={`${id}-hint`}
              />
            </div>
          )}
          {notAdmin && (
            <p role="alert" className="text-destructive">
              {notAdmin} {STAYS[state]}
            </p>
          )}
          {error !== null && !notAdmin && (
            <p role="alert" className="text-destructive">
              {barred && "You can't allow trading again. "}
              {errorMessage(error)} {isAnswer(error) && STAYS[state]}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel type="button" disabled={busy}>
              Go back
            </AlertDialogCancel>
            {!barred && (
              <Button type="submit" disabled={busy}>
                {busy ? "Allowing" : needsPassword ? "Sign in and allow" : "Allow trading again"}
              </Button>
            )}
          </AlertDialogFooter>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function whyNot({ role, name }: Session): string | null {
  if (!role || role === "admin") return null;
  return name
    ? `Only an admin can allow trading again. You are signed in as ${name}, a ${role}. Ask an admin to do it.`
    : `Only an admin can allow trading again. This page uses a script's token, which has the rights of a ${role}. An admin has to sign in.`;
}

/** The backend said no, so nothing changed. After a timeout nobody knows. */
const isAnswer = (error: unknown): boolean =>
  error instanceof ApiError && error.status >= 400 && error.status < 500;
