import { LoaderCircle } from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export function SignIn({ onSignedIn }: { onSignedIn: () => void | Promise<void> }) {
  const api = useApi();
  const id = useId();
  // The password stays in the field and out of React state, so it is gone once the field is cleared.
  const field = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => field.current?.focus(), []);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const password = input.value;
    input.value = "";
    if (!password) {
      setError("Enter your password.");
      input.focus();
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await (name.trim() ? api.signIn(password, name.trim()) : api.signIn(password));
    } catch (reason) {
      setError(errorMessage(reason));
      setBusy(false);
      input.focus();
      return;
    }
    await onSignedIn();
    setBusy(false);
  };

  return (
    <main className="grid min-h-dvh place-items-center bg-background p-4">
      <form
        noValidate
        onSubmit={(event) => void submit(event)}
        aria-labelledby={`${id}-title`}
        aria-busy={busy}
        className="grid w-full max-w-sm gap-4 rounded-lg border bg-card p-6 text-card-foreground"
      >
        <div className="grid gap-1">
          <h1 id={`${id}-title`} className="text-base font-semibold">
            Sign in to the workspace
          </h1>
          <p id={`${id}-hint`} className="text-muted-foreground">
            Leave the name empty to use the password set on your backend. This page does not keep
            your password.
          </p>
        </div>
        <div className="grid gap-2">
          <Label htmlFor={`${id}-name`}>Name</Label>
          <Input
            id={`${id}-name`}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={32}
            readOnly={busy}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <div className="grid gap-2">
          <Label htmlFor={`${id}-password`}>Password</Label>
          <Input
            ref={field}
            id={`${id}-password`}
            type="password"
            autoComplete="current-password"
            spellCheck={false}
            required
            readOnly={busy}
            aria-invalid={error !== null}
            aria-describedby={error ? `${id}-error ${id}-hint` : `${id}-hint`}
          />
          {error && (
            <p id={`${id}-error`} role="alert" className="text-destructive">
              {error}
            </p>
          )}
        </div>
        <Button type="submit" disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {busy ? "Signing in" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
