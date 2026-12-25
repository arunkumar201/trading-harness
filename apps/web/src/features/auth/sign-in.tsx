import {
  ArrowLeftIcon,
  Building2Icon,
  ChevronDownIcon,
  ClockAlertIcon,
  LoaderCircle,
  LockKeyholeIcon,
} from "lucide-react";
import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useSignInWays } from "@/api/queries";
import { CodeField } from "@/components/code-field";
import { PasswordField } from "@/components/password-field";
import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { forgotPath, leaveFor, type SignInReason } from "@/lib/route";
import { cn } from "@/lib/utils";

import { AuthFrame } from "./auth-frame";

interface Props {
  onSignedIn: () => void | Promise<void>;
  /** The password was right before the page was loaded again, so only the code is missing. */
  startAtCode?: boolean;
  /** Why the sign-in shows, when the person was in a moment ago. */
  reason?: SignInReason | null;
  /** From the address. None is the first one, which most installations never add to. */
  organisation?: string | null;
}

const REASONS: Record<SignInReason, string> = {
  ended:
    "Your session ended, because it ran out or was ended from somewhere else. Sign in to go back to where you were.",
  "signed-out": "You are signed out.",
  closed: "Your account is closed. What was private to you has been deleted.",
};

/** Too many tries, or an account that is turned off: trying again now can't help. */
const isLocked = (error: unknown): boolean =>
  error instanceof ApiError &&
  (error.code === "too_many_requests" ||
    error.code === "rate_limited" ||
    error.code === "account_off");

export function SignIn({
  onSignedIn,
  startAtCode = false,
  reason = null,
  organisation = null,
}: Props) {
  const [atCode, setAtCode] = useState(startAtCode);
  const [why, setWhy] = useState<string | null>(reason && REASONS[reason]);
  if (atCode) {
    return (
      <CodeStep
        onSignedIn={onSignedIn}
        onBack={(message) => {
          setWhy(message);
          setAtCode(false);
        }}
      />
    );
  }
  return (
    <PasswordStep
      why={why}
      organisation={organisation}
      onSignedIn={onSignedIn}
      onCode={() => setAtCode(true)}
    />
  );
}

interface PasswordStepProps {
  why: string | null;
  organisation: string | null;
  onSignedIn: () => void | Promise<void>;
  onCode: () => void;
}

function PasswordStep({ why, organisation, onSignedIn, onCode }: PasswordStepProps) {
  const api = useApi();
  const id = useId();
  const nameField = useRef<HTMLInputElement>(null);
  // The password stays in the field and out of React state, so it is gone once the field is cleared.
  const field = useRef<HTMLInputElement>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [locked, setLocked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const ways = useSignInWays(organisation).data;

  useEffect(() => nameField.current?.focus(), []);

  const goToCompany = async () => {
    if (busy) return;
    setError(null);
    setLocked(null);
    setBusy(true);
    try {
      leaveFor(await api.startCompanySignIn(organisation));
      // Still busy: the browser is on its way to another site.
    } catch (reason) {
      setLocked(errorMessage(reason));
      setBusy(false);
    }
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const password = input.value;
    input.value = "";
    if (organisation && !name.trim()) {
      setError("Enter your name and your password.");
      nameField.current?.focus();
      return;
    }
    if (!password) {
      setError("Enter your password.");
      input.focus();
      return;
    }
    setError(null);
    setLocked(null);
    setBusy(true);
    let answer;
    try {
      answer = await (organisation
        ? api.signIn(password, name.trim(), organisation)
        : name.trim()
          ? api.signIn(password, name.trim())
          : api.signIn(password));
    } catch (reason) {
      (isLocked(reason) ? setLocked : setError)(errorMessage(reason));
      setBusy(false);
      input.focus();
      return;
    }
    if (answer === "code") return onCode();
    await onSignedIn();
    setBusy(false);
  };

  return (
    <AuthFrame
      title={organisation ? `Sign in to ${organisation}` : "Sign in to the workspace"}
      footer={
        <Collapsible open={helpOpen} onOpenChange={setHelpOpen}>
          <CollapsibleTrigger asChild>
            <button
              type="button"
              className="inline-flex w-fit items-center gap-1.5 rounded-sm text-sm font-medium text-foreground underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span>Can’t sign in?</span>
              <ChevronDownIcon
                aria-hidden
                className={cn("size-3.5 transition-transform", helpOpen && "rotate-180")}
              />
            </button>
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-2.5">
            <ul className="grid list-disc gap-1.5 pl-4 text-xs leading-relaxed">
              <li>
                An admin of your workspace can send you a link for a new password, or to join.
              </li>
              {!organisation && (
                <li>
                  Your organisation may have a sign-in address of its own, which ends in /o/ and its
                  name. A name from there doesn’t work here. Your admin knows the address.
                </li>
              )}
              {organisation && (
                <li>
                  You are signing in to the organisation “{organisation}”. Check the address with
                  your admin if that isn’t yours.
                </li>
              )}
              <li>
                Whoever runs the server can leave the name empty and use the owner password from its
                settings, if it has one.
              </li>
            </ul>
          </CollapsibleContent>
        </Collapsible>
      }
    >
      {why && !locked && (
        <Alert variant="info" role="status">
          <ClockAlertIcon aria-hidden />
          <AlertDescription>{why}</AlertDescription>
        </Alert>
      )}
      {locked && (
        <Alert variant="destructive" role="alert">
          <LockKeyholeIcon aria-hidden />
          <AlertDescription>{locked}</AlertDescription>
        </Alert>
      )}
      <form
        noValidate
        onSubmit={(event) => void submit(event)}
        aria-label="Sign in to the workspace"
        aria-busy={busy}
        className="grid gap-4"
      >
        <div className="grid gap-1.5">
          <Label htmlFor={`${id}-name`}>Name</Label>
          <Input
            ref={nameField}
            id={`${id}-name`}
            autoComplete="username"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            maxLength={32}
            readOnly={busy}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        <PasswordField
          label="Password"
          ref={field}
          autoComplete="current-password"
          readOnly={busy}
          error={error}
          aside={
            ways?.forgot_password ? (
              <PlaceLink to={forgotPath(organisation)} className="text-xs">
                Forgot your password?
              </PlaceLink>
            ) : undefined
          }
        />
        <Button type="submit" disabled={busy} className="mt-1">
          {busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {busy ? "Signing in" : "Sign in"}
        </Button>
      </form>
      {ways?.company && (
        <div className="grid gap-4">
          <p className="flex items-center gap-3 text-xs text-muted-foreground before:h-px before:flex-1 before:bg-border after:h-px after:flex-1 after:bg-border">
            or
          </p>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            onClick={() => void goToCompany()}
            className="h-auto min-h-9 whitespace-normal"
          >
            <Building2Icon aria-hidden /> Sign in with {ways.company}
          </Button>
        </div>
      )}
    </AuthFrame>
  );
}

interface CodeStepProps {
  onSignedIn: () => void | Promise<void>;
  onBack: (why: string | null) => void;
}

function CodeStep({ onSignedIn, onBack }: CodeStepProps) {
  const api = useApi();
  const field = useRef<HTMLInputElement>(null);
  const form = useRef<HTMLFormElement>(null);
  const [recovery, setRecovery] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [locked, setLocked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const code = input.value.trim();
    if (code.replace(/\W/g, "").length < (recovery ? 16 : 6)) {
      setError(recovery ? "Enter all 16 characters." : "Enter all 6 digits.");
      input.focus();
      return;
    }
    input.value = "";
    setError(null);
    setLocked(null);
    setBusy(true);
    try {
      await api.signInWithCode(code);
    } catch (reason) {
      setBusy(false);
      // The time for the second step is over.
      if (reason instanceof ApiError && reason.code === "unauthorized")
        return onBack(reason.message);
      (isLocked(reason) ? setLocked : setError)(errorMessage(reason));
      input.focus();
      return;
    }
    await onSignedIn();
    setBusy(false);
  };

  return (
    <AuthFrame
      title="Two-step sign-in"
      lead={
        recovery
          ? "Enter one of the recovery codes that you saved. It works once."
          : "Open your authenticator app and enter the code for Trading harness."
      }
      footer={
        <button
          type="button"
          onClick={() => {
            setError(null);
            setRecovery(!recovery);
          }}
          className="rounded-sm text-sm font-medium text-foreground underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
        >
          {recovery ? "Use the code from the app" : "Lost your phone? Use a recovery code"}
        </button>
      }
    >
      {locked && (
        <Alert variant="destructive" role="alert">
          <LockKeyholeIcon aria-hidden />
          <AlertDescription>{locked}</AlertDescription>
        </Alert>
      )}
      <form
        ref={form}
        noValidate
        onSubmit={(event) => void submit(event)}
        aria-label="Two-step sign-in"
        aria-busy={busy}
        className="grid gap-4"
      >
        <CodeField
          key={recovery ? "recovery" : "app"}
          ref={field}
          recovery={recovery}
          readOnly={busy}
          error={error}
          onComplete={() => form.current?.requestSubmit()}
        />
        <Button type="submit" disabled={busy}>
          {busy && <LoaderCircle className="animate-spin" aria-hidden />}
          {busy ? "Checking" : "Continue"}
        </Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={() => onBack(null)}>
          <ArrowLeftIcon aria-hidden /> Use another account
        </Button>
      </form>
    </AuthFrame>
  );
}
