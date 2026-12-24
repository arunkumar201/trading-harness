import { ArrowLeftIcon, LoaderCircle, MailIcon } from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { signInOf } from "@/lib/route";

import { AuthFrame } from "./auth-frame";

/** Says the same whether or not there is such an account, so that nobody can look them up here. */
export function ForgotPassword({ organisation }: { organisation: string | null }) {
  const api = useApi();
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [asked, setAsked] = useState(false);
  useEffect(() => field.current?.focus(), []);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    const who = field.current?.value.trim() ?? "";
    if (!who) {
      setError("Enter your name or your e-mail address.");
      field.current?.focus();
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await api.forgotPassword(who, organisation);
      setAsked(true);
    } catch (reason) {
      setError(errorMessage(reason));
      field.current?.focus();
    } finally {
      setBusy(false);
    }
  };

  const back = (
    <PlaceLink to={signInOf(organisation)} className="inline-flex items-center gap-1">
      <ArrowLeftIcon aria-hidden className="size-3.5" /> Back to the sign-in
    </PlaceLink>
  );
  if (asked) {
    return (
      <AuthFrame title="Look in your mail" footer={back}>
        <div role="status" className="flex gap-2 rounded-md border bg-card p-3">
          <MailIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
          <div className="grid gap-2">
            <p>
              If there is an account with an e-mail address for what you entered, a link to choose a
              new password is on its way. It works once, for an hour.
            </p>
            <p className="text-muted-foreground">
              Nothing after a few minutes? Look in your junk mail, or ask an admin of your workspace
              for a link.
            </p>
          </div>
        </div>
      </AuthFrame>
    );
  }
  return (
    <AuthFrame
      title="Forgot your password?"
      lead={
        organisation
          ? `We send you a link to choose a new one in ${organisation}.`
          : "We send you a link to choose a new one."
      }
      footer={back}
    >
      <form
        noValidate
        aria-label="Forgot your password?"
        aria-busy={busy}
        onSubmit={(event) => void submit(event)}
        className="grid gap-4"
      >
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-who`}>Name or e-mail address</Label>
          <Input
            ref={field}
            id={`${id}-who`}
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            maxLength={254}
            readOnly={busy}
            aria-invalid={error !== null}
            aria-describedby={error ? `${id}-error` : undefined}
          />
          {error && (
            <p id={`${id}-error`} role="alert" className="text-destructive">
              {error}
            </p>
          )}
        </div>
        <Button type="submit" disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {busy ? "One moment" : "Send me a link"}
        </Button>
      </form>
    </AuthFrame>
  );
}
