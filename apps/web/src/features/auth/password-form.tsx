import { CheckIcon, LoaderCircle, MinusIcon } from "lucide-react";
import { type SubmitEvent, useEffect, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { PasswordField } from "@/components/password-field";
import { Button } from "@/components/ui/button";

export const MIN_PASSWORD = 12;
/** By character, as the backend counts. */
export const isLongEnough = (password: string): boolean => [...password].length >= MIN_PASSWORD;

interface Props {
  currentLabel: string;
  focus?: boolean;
  onChanged: () => void | Promise<void>;
}

/** Choosing a new password for yourself. It signs you out everywhere else. */
export function PasswordForm({ currentLabel, focus = false, onChanged }: Props) {
  const api = useApi();
  const current = useRef<HTMLInputElement>(null);
  const next = useRef<HTMLInputElement>(null);
  const again = useRef<HTMLInputElement>(null);
  const [problem, setProblem] = useState<{ in: "current" | "next" | "again"; text: string }>();
  // Only what is true of them, never the passwords.
  const [long, setLong] = useState(false);
  const [same, setSame] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (focus) current.current?.focus();
  }, [focus]);

  const look = () => {
    const chosen = next.current?.value ?? "";
    setLong(isLongEnough(chosen));
    setSame(chosen !== "" && chosen === again.current?.value);
  };
  const fail = (where: "current" | "next" | "again", text: string) => {
    setProblem({ in: where, text });
    ({ current, next, again })[where].current?.focus();
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    const [old, chosen] = [current.current?.value ?? "", next.current?.value ?? ""];
    if (!old) return fail("current", "Enter this first.");
    if (!isLongEnough(chosen)) return fail("next", `Use at least ${MIN_PASSWORD} characters.`);
    if (chosen === old) return fail("next", "Choose a password that you don’t use yet.");
    if (chosen !== again.current?.value) return fail("again", "The two new passwords differ.");
    setProblem(undefined);
    setBusy(true);
    try {
      await api.changePassword(old, chosen);
    } catch (reason) {
      setBusy(false);
      const wrong = reason instanceof ApiError && reason.code === "wrong_password";
      if (wrong && current.current) current.current.value = "";
      return fail(wrong ? "current" : "next", errorMessage(reason));
    }
    for (const field of [current, next, again]) if (field.current) field.current.value = "";
    look();
    await onChanged();
    setBusy(false);
  };

  const errorIn = (where: "current" | "next" | "again") =>
    problem?.in === where ? problem.text : null;
  return (
    <form
      noValidate
      aria-label="Change your password"
      aria-busy={busy}
      onSubmit={(event) => void submit(event)}
      className="grid max-w-sm gap-4"
    >
      <PasswordField
        label={currentLabel}
        ref={current}
        autoComplete="current-password"
        readOnly={busy}
        error={errorIn("current")}
      />
      <PasswordField
        label="New password"
        ref={next}
        autoComplete="new-password"
        readOnly={busy}
        error={errorIn("next")}
        onInput={look}
      />
      <PasswordField
        label="New password again"
        ref={again}
        autoComplete="new-password"
        readOnly={busy}
        error={errorIn("again")}
        onInput={look}
      />
      <ul className="grid gap-1 text-muted-foreground">
        <Rule met={long}>{MIN_PASSWORD} characters or more. Four random words work well.</Rule>
        <Rule met={same}>The same password twice</Rule>
      </ul>
      <Button type="submit" disabled={busy} className="w-fit">
        {busy && <LoaderCircle className="animate-spin" aria-hidden />}
        {busy ? "Saving" : "Change password"}
      </Button>
    </form>
  );
}

function Rule({ met, children }: { met: boolean; children: React.ReactNode }) {
  const Icon = met ? CheckIcon : MinusIcon;
  return (
    <li className="flex items-center gap-1.5">
      <Icon aria-hidden className={met ? "size-3.5 text-primary" : "size-3.5"} />
      <span>
        {children}
        <span className="sr-only">{met ? ": done" : ": not yet"}</span>
      </span>
    </li>
  );
}
