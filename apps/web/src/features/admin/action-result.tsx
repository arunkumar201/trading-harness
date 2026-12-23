import { type RefObject, type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useSession } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import { type AdminAction, needsNewLogin } from "./use-admin-action";

interface Props {
  action: AdminAction;
  /** The button that makes the change. It gets the focus back after a new sign-in. */
  button: RefObject<HTMLButtonElement | null>;
}

/** Why a change failed, or the question to sign in again. Put it outside the form it belongs to. */
export function ActionResult({ action, button }: Props) {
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
  const name = useSession().data?.name;
  const id = useId();
  // Out of React state, so it is gone once the field is cleared.
  const field = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => field.current?.focus(), []);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const password = input.value;
    input.value = "";
    input.focus();
    if (!password) return setError("Enter your password.");
    setError(null);
    setBusy(true);
    try {
      await (name ? api.signIn(password, name) : api.signIn(password));
    } catch (reason) {
      setBusy(false);
      return setError(errorMessage(reason));
    }
    onSignedIn();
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
          Nothing was changed. This needs a sign-in from the last few minutes
          {name ? `, as ${name}` : ""}.
        </p>
      </div>
      <Label htmlFor={`${id}-password`}>Your password</Label>
      <div className="flex gap-2">
        <Input
          ref={field}
          id={`${id}-password`}
          type="password"
          autoComplete="current-password"
          spellCheck={false}
          readOnly={busy}
          aria-invalid={error !== null}
          aria-describedby={error ? `${id}-error ${id}-hint` : `${id}-hint`}
          className="h-8"
        />
        <Button type="submit" size="sm" disabled={busy}>
          {busy ? "Signing in" : "Sign in again"}
        </Button>
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </form>
  );
}
