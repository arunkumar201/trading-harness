import { type RefObject, type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useSession } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { leaveFor } from "@/lib/route";

import { signInAgain } from "./sign-in-again";
import { type AdminAction, needsNewLogin } from "./use-admin-action";

interface Props {
  action: AdminAction;
  /** The button that makes the change. It gets the focus back after a new sign-in. */
  button: RefObject<HTMLButtonElement | null>;
}

/** Why a change failed, or the question to sign in again. Put it outside the form it belongs to. */
export function ActionResult({ action, button }: Props) {
  const isAdmin = useSession().data?.role === "admin";
  if (needsNewLogin(action.error)) {
    return (
      <SignInAgain
        onSignedIn={() => {
          action.setRenewed();
          button.current?.focus();
        }}
      />
    );
  }
  if (action.error) {
    return (
      <p role="alert" className="text-destructive">
        {errorMessage(action.error)}
        {isAdmin && action.error instanceof ApiError && action.error.code === "plan_limit" && (
          <>
            {" "}
            <PlaceLink to="/account/plan?view=plans" className="text-inherit">
              See the plans
            </PlaceLink>
          </>
        )}
      </p>
    );
  }
  return (
    <p role="status" className={action.renewed ? undefined : "sr-only"}>
      {action.renewed &&
        "You are signed in again. Nothing was changed yet: press the button once more."}
    </p>
  );
}

function SignInAgain({ onSignedIn }: { onSignedIn: () => void }) {
  const api = useApi();
  const session = useSession().data;
  const name = session?.name;
  const id = useId();
  // Out of React state, so it is gone once the field is cleared.
  const field = useRef<HTMLInputElement>(null);
  const [step, setStep] = useState<"password" | "code">("password");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => document.getElementById(`${id}-${step}`)?.focus(), [id, step]);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const typed = input.value;
    input.value = "";
    input.focus();
    if (!typed) return setError(step === "code" ? "Enter the code." : "Enter your password.");
    setError(null);
    setBusy(true);
    try {
      if (step === "code") {
        await api.signInWithCode(typed);
      } else if ((await signInAgain(api, typed, session)) === "code") {
        setBusy(false);
        return setStep("code");
      }
    } catch (reason) {
      setBusy(false);
      // The five minutes for the code are over.
      if (reason instanceof ApiError && reason.code === "unauthorized") setStep("password");
      return setError(errorMessage(reason));
    }
    onSignedIn();
  };

  const withCompany = async () => {
    setError(null);
    setBusy(true);
    try {
      leaveFor(await api.startCompanySignIn(session?.organisation?.slug ?? null, true));
    } catch (reason) {
      setBusy(false);
      setError(errorMessage(reason));
    }
  };

  return (
    <form
      noValidate
      aria-labelledby={`${id}-title`}
      aria-busy={busy}
      onSubmit={(event) => void submit(event)}
      className="grid gap-2 rounded-md border p-3"
    >
      <div>
        <h3 id={`${id}-title`} className="font-medium">
          Sign in again
        </h3>
        <p id={`${id}-hint`} className="text-muted-foreground">
          {step === "code"
            ? "Enter the code from your authenticator app, or a recovery code."
            : `Nothing was changed. This needs a sign-in from the last few minutes${name ? `, as ${name}` : ""}.`}
        </p>
      </div>
      <Label htmlFor={`${id}-${step}`}>{step === "code" ? "Code" : "Your password"}</Label>
      <div className="flex gap-2">
        <Input
          key={step}
          ref={field}
          id={`${id}-${step}`}
          type={step === "code" ? "text" : "password"}
          autoComplete={step === "code" ? "one-time-code" : "current-password"}
          spellCheck={false}
          readOnly={busy}
          aria-invalid={error !== null}
          aria-describedby={error ? `${id}-error ${id}-hint` : `${id}-hint`}
          className="h-8"
        />
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Signing in" : step === "code" ? "Continue" : "Sign in again"}
        </Button>
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {session?.company && step === "password" && (
        <div className="grid gap-1">
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="w-fit"
            disabled={busy}
            onClick={() => void withCompany()}
          >
            Use your company’s sign-in
          </Button>
          <p className="text-muted-foreground">
            It leaves this page, so what you typed here has to be entered again.
          </p>
        </div>
      )}
    </form>
  );
}
