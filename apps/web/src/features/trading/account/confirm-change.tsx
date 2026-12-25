import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, type SubmitEvent, useId, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useSession } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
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
import { signInAgain } from "@/features/session/sign-in-again";

interface Props {
  title: string;
  description: string;
  /** What the button says, while nothing is wrong, while it works and when it signs in first. */
  words: { confirm: string; busy: string; signIn: string };
  /** What stays as it is when the change does not go through. */
  stays: string;
  /** What this person can't do, for a refusal of the backend: "You can't ... ". */
  cannot: string;
  /** Known beforehand: this person may not make the change. */
  notAllowed: string | null;
  isPending: boolean;
  send: () => Promise<AccountSnapshot>;
  /** What the change needs to know. `isReady` is asked before it is sent. */
  fields?: ReactNode;
  isReady?: () => boolean;
  /** The button that opens the question. */
  children: ReactNode;
}

/**
 * Asks before a change that allows more trading, or less. When the sign-in is not a recent one, it
 * takes the password here, and the code of someone with two-step sign-in, and goes on.
 */
export function ConfirmChange({
  title,
  description,
  words,
  stays,
  cannot,
  notAllowed,
  isPending,
  send,
  fields,
  isReady,
  children,
}: Props) {
  const id = useId();
  const api = useApi();
  const queries = useQueryClient();
  const session = useSession().data;
  const [open, setOpen] = useState(false);
  const [signingIn, setSigningIn] = useState(false);
  const [asks, setAsks] = useState<"password" | "code" | null>(null);
  const [error, setError] = useState<unknown>(null);
  const busy = isPending || signingIn;
  // Trying again can't help: this caller may not do it.
  const barred = notAllowed !== null || (error instanceof ApiError && error.status === 403);

  const change = async () => {
    setError(null);
    try {
      await send();
      setOpen(false);
    } catch (failure) {
      const stale = failure instanceof ApiError && failure.code === "fresh_login_required";
      setAsks(stale ? "password" : null);
      setError(stale ? null : failure);
    }
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy || barred) return;
    if (!asks) return isReady?.() === false ? undefined : change();
    // Read once and cleared, so neither a password nor a code is kept anywhere.
    const field = event.currentTarget.elements.namedItem(asks) as HTMLInputElement;
    const typed = field.value;
    field.value = "";
    if (!typed) return field.focus();
    setError(null);
    setSigningIn(true);
    try {
      if (asks === "code") {
        await api.signInWithCode(typed);
      } else {
        const answer = await signInAgain(api, typed, session);
        if (answer === "code") return setAsks("code");
      }
    } catch (failure) {
      setError(failure);
      // The five minutes for the code are over.
      if (failure instanceof ApiError && failure.code === "unauthorized") setAsks("password");
      field.focus();
      return;
    } finally {
      setSigningIn(false);
    }
    await change();
  };

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (busy) return;
        setError(null);
        setAsks(null);
        // The role may have changed since the page was opened.
        if (next) void queries.invalidateQueries({ queryKey: keys.session });
        setOpen(next);
      }}
    >
      <AlertDialogTrigger asChild>{children}</AlertDialogTrigger>
      <AlertDialogContent>
        <form className="contents" noValidate onSubmit={(event) => void submit(event)}>
          <AlertDialogHeader>
            <AlertDialogTitle>{title}</AlertDialogTitle>
            <AlertDialogDescription>{description}</AlertDialogDescription>
          </AlertDialogHeader>
          {!asks && !barred && fields}
          {asks && !barred && (
            <div className="grid gap-2">
              <p id={`${id}-hint`}>
                {asks === "code"
                  ? "Enter the code from your authenticator app, or a recovery code."
                  : `Your sign-in is not a recent one, and this needs one. Type ${
                      session?.name ? `the password of ${session.name}` : "your password"
                    } to go on.`}
              </p>
              <Label htmlFor={id}>{asks === "code" ? "Code" : "Password"}</Label>
              <Input
                key={asks}
                // The person has just pressed the button that asks for it.
                // oxlint-disable-next-line jsx-a11y/no-autofocus
                autoFocus
                id={id}
                name={asks}
                type={asks === "code" ? "text" : "password"}
                autoComplete={asks === "code" ? "one-time-code" : "current-password"}
                spellCheck={false}
                readOnly={busy}
                aria-describedby={`${id}-hint`}
              />
            </div>
          )}
          {notAllowed && (
            <p role="alert" className="text-destructive">
              {notAllowed} {stays}
            </p>
          )}
          {error !== null && !notAllowed && (
            <p role="alert" className="text-destructive">
              {barred && `${cannot} `}
              {errorMessage(error)} {isAnswer(error) && stays}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel type="button" disabled={busy}>
              Go back
            </AlertDialogCancel>
            {!barred && (
              <Button type="submit" disabled={busy}>
                {busy ? words.busy : asks ? words.signIn : words.confirm}
              </Button>
            )}
          </AlertDialogFooter>
        </form>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/** The backend said no, so nothing changed. After a timeout nobody knows. */
const isAnswer = (error: unknown): boolean =>
  error instanceof ApiError && error.status >= 400 && error.status < 500;
