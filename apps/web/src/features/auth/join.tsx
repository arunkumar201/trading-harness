import { Building2Icon, CircleAlertIcon, LoaderCircle } from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import type { Offer } from "@/api/types";
import { LoadingState } from "@/components/panel-states";
import { PasswordField } from "@/components/password-field";
import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { navigate, signInPath } from "@/lib/route";

import { AuthFrame } from "./auth-frame";
import { USER_NAME, USER_NAME_HELP } from "./gates";
import {
  checkPasswordPair,
  EMPTY_PASSWORD_CHECK,
  isLongEnough,
  MIN_PASSWORD,
  type PasswordCheck,
  PasswordGuidance,
} from "./password-form";

/** Opened with a link that an admin made: to make an account, or to choose a new password. */
export function Join({ onSignedIn }: { onSignedIn: () => Promise<void> }) {
  const api = useApi();
  const [secret] = useState(() => location.hash.slice(1));
  const [offer, setOffer] = useState<Offer | null>(null);
  const [problem, setProblem] = useState(
    secret ? null : "This address has no link in it. Open the whole link that you were sent.",
  );

  useEffect(() => {
    // Out of the address, so that it stays in no history and no screenshot.
    if (location.hash) history.replaceState(history.state, "", location.pathname);
    if (!secret) return;
    let here = true;
    api.lookAtLink(secret).then(
      (found) => here && setOffer(found),
      (error: unknown) => here && setProblem(errorMessage(error)),
    );
    return () => {
      here = false;
    };
  }, [api, secret]);

  if (problem) {
    return (
      <AuthFrame title="This link doesn’t work" lead={problem}>
        <p>
          <PlaceLink to={signInPath()}>Go to the sign-in</PlaceLink>
        </p>
      </AuthFrame>
    );
  }
  if (!offer) return <LoadingState label="Looking at the link" />;
  return <Accept offer={offer} secret={secret} onSignedIn={onSignedIn} />;
}

function Accept({
  offer,
  secret,
  onSignedIn,
}: {
  offer: Offer;
  secret: string;
  onSignedIn: () => Promise<void>;
}) {
  const api = useApi();
  const id = useId();
  const nameField = useRef<HTMLInputElement>(null);
  const password = useRef<HTMLInputElement>(null);
  const again = useRef<HTMLInputElement>(null);
  const [check, setCheck] = useState<PasswordCheck>(EMPTY_PASSWORD_CHECK);
  const [problem, setProblem] = useState<{
    in: "name" | "password" | "again" | "form";
    text: string;
  }>();
  const [busy, setBusy] = useState(false);
  useEffect(() => (nameField.current ?? password.current)?.focus(), []);

  const look = () =>
    setCheck(checkPasswordPair(password.current?.value ?? "", again.current?.value ?? ""));

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    const name = offer.user ?? nameField.current?.value.trim().toLowerCase() ?? "";
    const chosen = password.current?.value ?? "";
    const fail = (where: "name" | "password" | "again", text: string) => {
      setProblem({ in: where, text });
      ({ name: nameField, password, again })[where].current?.focus();
    };
    if (!USER_NAME.test(name)) return fail("name", USER_NAME_HELP);
    if (!isLongEnough(chosen)) return fail("password", `Use at least ${MIN_PASSWORD} characters.`);
    if (chosen !== again.current?.value) return fail("again", "The two passwords differ.");
    setProblem(undefined);
    setBusy(true);
    try {
      await api.acceptLink({ secret, password: chosen, ...(!offer.user && { name }) });
    } catch (error) {
      setBusy(false);
      const refused = error instanceof ApiError ? error.code : null;
      if (refused === "conflict" && !offer.user) return fail("name", errorMessage(error));
      if (refused === "invalid_request") return fail("password", errorMessage(error));
      return setProblem({ in: "form", text: errorMessage(error) });
    }
    const { slug } = offer.organisation;
    try {
      // With two-step sign-in the code is asked for on the sign-in screen.
      if ((await api.signIn(chosen, name, slug)) !== "code") return await onSignedIn();
    } catch {
      // The account is there, so the sign-in screen can say what is wrong.
    }
    navigate(slug === "default" ? "/sign-in" : `/o/${slug}`, { replace: true });
  };

  const errorIn = (where: "name" | "password" | "again" | "form") =>
    problem?.in === where ? problem.text : null;
  const { name: organisation } = offer.organisation;
  return (
    <AuthFrame
      title={offer.user ? "Choose a new password" : `Join ${organisation}`}
      lead={
        offer.user
          ? `For ${offer.user} in ${organisation}. You are then signed out everywhere else, and your brokers are disconnected.`
          : `You were invited as ${offer.role === "admin" ? "an admin" : `a ${offer.role}`}. Choose a name and a password that only you know.`
      }
      footer="This link works once. If someone you don’t know sent it, close this page."
    >
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-background px-3 py-2 text-xs">
        <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
          <Building2Icon aria-hidden className="size-3.5 text-primary" />
          {organisation}
        </span>
        <Badge variant="outline">
          {offer.user ? `Reset for ${offer.user}` : `Role: ${offer.role}`}
        </Badge>
      </div>
      <form
        noValidate
        aria-label={offer.user ? "Choose a new password" : `Join ${organisation}`}
        aria-busy={busy}
        onSubmit={(event) => void submit(event)}
        className="grid gap-4"
      >
        {!offer.user && (
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-name`}>Name</Label>
            <Input
              ref={nameField}
              id={`${id}-name`}
              autoComplete="username"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={32}
              readOnly={busy}
              aria-invalid={errorIn("name") !== null}
              aria-describedby={errorIn("name") ? `${id}-name-error` : `${id}-name-hint`}
            />
            {errorIn("name") && (
              <p id={`${id}-name-error`} role="alert" className="text-destructive">
                {errorIn("name")}
              </p>
            )}
            {!errorIn("name") && (
              <p id={`${id}-name-hint`} className="text-xs text-muted-foreground">
                You sign in with it. No spaces, such as asha.rao.
              </p>
            )}
          </div>
        )}
        <PasswordField
          label="Password"
          ref={password}
          autoComplete="new-password"
          readOnly={busy}
          error={errorIn("password")}
          onInput={look}
        />
        <PasswordField
          label="Password again"
          ref={again}
          autoComplete="new-password"
          readOnly={busy}
          error={errorIn("again")}
          onInput={look}
        />
        <PasswordGuidance check={check} />
        {errorIn("form") && (
          <Alert variant="destructive" role="alert">
            <CircleAlertIcon aria-hidden />
            <AlertDescription>{errorIn("form")}</AlertDescription>
          </Alert>
        )}
        <Button type="submit" disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {busy ? "One moment" : offer.user ? "Save and sign in" : "Join"}
        </Button>
      </form>
    </AuthFrame>
  );
}
