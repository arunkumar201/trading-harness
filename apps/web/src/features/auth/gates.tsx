import { InfoIcon, LoaderCircle, LogOutIcon } from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useSession } from "@/api/queries";
import { PasswordField } from "@/components/password-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { useSignOut } from "@/features/session/use-sign-out";

import { AuthFrame } from "./auth-frame";
import {
  checkPasswordPair,
  EMPTY_PASSWORD_CHECK,
  isLongEnough,
  MIN_PASSWORD,
  type PasswordCheck,
  PasswordForm,
  PasswordGuidance,
} from "./password-form";
import { TwoStepSetupFlow } from "./two-step-setup";

export const USER_NAME = /^[a-z0-9][a-z0-9._-]{0,31}$/;
export const USER_NAME_HELP =
  "Use a short name without spaces, such as asha.rao: letters, digits, dots, dashes or underscores, 32 at most.";

/** Somebody else chose this person's password. */
export function ChoosePassword({ onDone }: { onDone: () => Promise<void> }) {
  const name = useSession().data?.name;
  return (
    <AuthFrame
      title="Choose your own password"
      lead={`You signed in${name ? ` as ${name}` : ""} with a temporary password that someone gave you. Replace it with one that only you know.`}
      footer={<LeaveForNow />}
    >
      <PasswordForm currentLabel="Temporary password" focus onChanged={onDone} />
    </AuthFrame>
  );
}

export function RequireTwoStep({
  onTurnedOn,
  onDone,
}: {
  onTurnedOn: () => void;
  onDone: () => Promise<void>;
}) {
  const [on, setOn] = useState(false);
  return (
    <AuthFrame
      title="Set up two-step sign-in"
      lead="Your workspace asks for a code from your phone on top of the password. It takes a minute, and you need an authenticator app."
      // Not beside the recovery codes: whoever leaves then has lost them.
      footer={on ? undefined : <LeaveForNow />}
    >
      <TwoStepSetupFlow
        onTurnedOn={() => {
          setOn(true);
          onTurnedOn();
        }}
        onDone={onDone}
      />
    </AuthFrame>
  );
}

function LeaveForNow() {
  const signOut = useSignOut();
  const [error, setError] = useState<string | null>(null);
  return (
    <>
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2"
        onClick={() => signOut().catch((reason: unknown) => setError(errorMessage(reason)))}
      >
        <LogOutIcon aria-hidden /> Sign out for now
      </Button>
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </>
  );
}

interface SetupProps {
  onSignedIn: () => Promise<void>;
  onSkip: () => void;
}

/** Nobody has an account yet. Whoever sees this may make the first one: the backend checks that. */
export function FirstAdmin({ onSignedIn, onSkip }: SetupProps) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const owner = useSession().data?.required;
  const nameField = useRef<HTMLInputElement>(null);
  const password = useRef<HTMLInputElement>(null);
  const again = useRef<HTMLInputElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const [check, setCheck] = useState<PasswordCheck>(EMPTY_PASSWORD_CHECK);
  const [problem, setProblem] = useState<{ in: "name" | "password" | "again"; text: string }>();
  useEffect(() => nameField.current?.focus(), []);

  const look = () =>
    setCheck(checkPasswordPair(password.current?.value ?? "", again.current?.value ?? ""));

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = nameField.current?.value.trim().toLowerCase() ?? "";
    const chosen = password.current?.value ?? "";
    const fail = (where: "name" | "password" | "again", text: string) => {
      setProblem({ in: where, text });
      ({ name: nameField, password, again })[where].current?.focus();
    };
    if (!USER_NAME.test(name)) return fail("name", USER_NAME_HELP);
    if (!isLongEnough(chosen)) return fail("password", `Use at least ${MIN_PASSWORD} characters.`);
    if (chosen !== again.current?.value) return fail("again", "The two passwords differ.");
    setProblem(undefined);
    await action.run(async () => {
      // Not temporary: whoever chose it is the one who will use it.
      await api.addUser({ name, role: "admin", password: chosen, temporary: false });
      await api.signIn(chosen, name);
      await onSignedIn();
    });
  };

  const errorIn = (where: "name" | "password" | "again") =>
    problem?.in === where ? problem.text : null;
  return (
    <AuthFrame
      title="Make the first admin account"
      lead="You are the first one here. This account can add everyone else and decide what they may do. From then on, nobody gets in without signing in."
      footer={
        <div className="grid gap-1">
          <Button variant="ghost" size="sm" className="-ml-2 w-fit" onClick={onSkip}>
            {owner ? "Not now" : "Continue without an account"}
          </Button>
          <p className="text-xs">
            {owner
              ? "You can do this later from the account menu. Until then only the owner password works."
              : "Only this computer can open the app until there is an account. You can make one later from the account menu."}
          </p>
        </div>
      }
    >
      <form
        noValidate
        aria-label="Make the first admin account"
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid gap-4"
      >
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-name`}>Name</Label>
          <Input
            ref={nameField}
            id={`${id}-name`}
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={32}
            readOnly={action.busy}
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
        <PasswordField
          label="Password"
          ref={password}
          autoComplete="new-password"
          readOnly={action.busy}
          error={errorIn("password")}
          onInput={look}
        />
        <PasswordField
          label="Password again"
          ref={again}
          autoComplete="new-password"
          readOnly={action.busy}
          error={errorIn("again")}
          onInput={look}
        />
        <PasswordGuidance check={check} />
        <Button ref={button} type="submit" disabled={action.busy}>
          {action.busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {action.busy ? "Making the account" : "Make the account"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
    </AuthFrame>
  );
}

/** Opened from another computer before there is any way to sign in. */
export function NotSetUp({ onRetry }: { onRetry: () => void }) {
  return (
    <AuthFrame
      title="This workspace isn’t set up yet"
      lead="Nobody has an account here, so it only opens on the computer that it runs on."
      footer="If someone else runs it for you, ask them to do this."
    >
      <div className="grid gap-4">
        <Alert variant="info" role="status">
          <InfoIcon aria-hidden />
          <AlertDescription>
            If you run it, open it on that computer and make the first admin account there. The
            README has the other ways, under “The first sign-in”.
          </AlertDescription>
        </Alert>
        <Button variant="outline" className="w-fit" onClick={onRetry}>
          Look again
        </Button>
      </div>
    </AuthFrame>
  );
}
