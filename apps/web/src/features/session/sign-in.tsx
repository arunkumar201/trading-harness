import { LoaderCircle } from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, errorMessage, type HarnessApi } from "@/api/client";
import { useApi } from "@/api/context";
import type { Session } from "@/api/types";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** Who the backend says is here now. The right password alone doesn't mean that the cookie was kept. */
async function confirmSession(api: HarnessApi): Promise<Session> {
  let session: Session;
  try {
    session = await api.getSession();
  } catch {
    // The password was right. If the backend is gone now, the panels say so.
    return { required: true, authenticated: true, role: null, name: null };
  }
  if (session.required && !session.authenticated) {
    throw new ApiError(
      "cookie_refused",
      location.protocol === "https:"
        ? "The password is right, but this browser didn't keep the sign-in. Allow cookies for this site and try again."
        : "The password is right, but this browser didn't keep the sign-in, because this address isn't secure. Open the app over https, or on the computer that runs it at localhost.",
    );
  }
  return session;
}

export function SignIn({ onSignedIn }: { onSignedIn: (session: Session) => void }) {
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
    let session: Session;
    try {
      await (name.trim() ? api.signIn(password, name.trim()) : api.signIn(password));
      session = await confirmSession(api);
    } catch (reason) {
      setError(errorMessage(reason));
      setBusy(false);
      input.focus();
      return;
    }
    setBusy(false);
    onSignedIn(session);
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
