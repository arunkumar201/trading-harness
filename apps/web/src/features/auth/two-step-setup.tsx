import { AlertTriangleIcon, CheckIcon, CopyIcon, DownloadIcon, LoaderCircle } from "lucide-react";
import { type SubmitEvent, useEffect, useMemo, useRef, useState } from "react";
import { encode } from "uqr";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import type { TwoStepSetup } from "@/api/types";
import { CodeField } from "@/components/code-field";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

/** Turning two-step sign-in on: scan, prove it with a code, then save the recovery codes. */
export function TwoStepSetupFlow({
  onTurnedOn,
  onDone,
}: {
  /** It is on, and the recovery codes show. Keep this mounted: they can't be asked for again. */
  onTurnedOn?: () => void;
  /** The person says that the recovery codes are saved. */
  onDone: () => void | Promise<void>;
}) {
  const api = useApi();
  const action = useAdminAction();
  const start = useRef<HTMLButtonElement>(null);
  const [setup, setSetup] = useState<TwoStepSetup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  if (codes) return <RecoveryCodes codes={codes} onDone={onDone} />;
  if (setup) {
    return (
      <Scan
        setup={setup}
        onCodes={(made) => {
          onTurnedOn?.();
          setCodes(made);
        }}
      />
    );
  }
  return (
    <div className="grid max-w-md gap-3">
      <Button
        ref={start}
        className="w-fit"
        disabled={action.busy}
        onClick={() => void action.run(async () => setSetup(await api.beginTwoStep()))}
      >
        {action.busy && <LoaderCircle className="animate-spin" aria-hidden />}
        {action.busy ? "One moment" : "Set up two-step sign-in"}
      </Button>
      <ActionResult action={action} button={start} />
    </div>
  );
}

function Scan({ setup, onCodes }: { setup: TwoStepSetup; onCodes: (codes: string[]) => void }) {
  const api = useApi();
  const form = useRef<HTMLFormElement>(null);
  const field = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);

  const groupedSecret = setup.secret.match(/.{1,4}/g)?.join(" ") ?? setup.secret;

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const input = field.current;
    if (busy || !input) return;
    const code = input.value.replace(/\s/g, "");
    if (!/^\d{6}$/.test(code)) {
      setError("Enter all 6 digits.");
      return input.focus();
    }
    input.value = "";
    setError(null);
    setBusy(true);
    try {
      onCodes(await api.confirmTwoStep(code));
    } catch (reason) {
      setBusy(false);
      setError(errorMessage(reason));
      input.focus();
    }
  };

  return (
    <ol className="grid gap-5">
      <li className="grid gap-3 sm:grid-cols-[auto_1fr] sm:items-center">
        <QrCode text={setup.uri} />
        <div className="grid gap-2">
          <p className="font-medium">1. Scan this with an authenticator app</p>
          <p className="text-xs leading-relaxed text-muted-foreground">
            Google Authenticator, Microsoft Authenticator, 1Password and others all work. Can’t
            scan? Type this key into the app:
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="w-fit rounded-md border border-border bg-background px-2.5 py-1 font-mono text-xs tracking-wide break-all">
              {groupedSecret}
            </code>
            <Button
              type="button"
              size="xs"
              variant="outline"
              onClick={() => {
                navigator.clipboard?.writeText(setup.secret).then(
                  () => setCopiedKey(true),
                  () => {},
                );
              }}
            >
              {copiedKey ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
              {copiedKey ? "Copied key" : "Copy key"}
            </Button>
          </div>
        </div>
      </li>
      <li className="grid gap-3">
        <p className="font-medium">2. Enter the code that the app shows</p>
        <p className="text-xs leading-relaxed text-muted-foreground">
          Turning it on signs you out everywhere else and removes your assistants’ keys.
        </p>
        <form
          ref={form}
          noValidate
          aria-label="Prove the authenticator app"
          aria-busy={busy}
          onSubmit={(event) => void submit(event)}
          className="grid max-w-56 gap-3"
        >
          <CodeField
            ref={field}
            readOnly={busy}
            error={error}
            onComplete={() => form.current?.requestSubmit()}
          />
          <Button type="submit" disabled={busy}>
            {busy && <LoaderCircle className="animate-spin" aria-hidden />}
            {busy ? "Checking" : "Turn on"}
          </Button>
        </form>
      </li>
    </ol>
  );
}

function QrCode({ text }: { text: string }) {
  const { size, path } = useMemo(() => {
    const { data, size } = encode(text, { border: 2 });
    const path = data
      .flatMap((row, y) => row.map((dark, x) => (dark ? `M${x} ${y}h1v1h-1z` : "")))
      .join("");
    return { size, path };
  }, [text]);
  // Always dark on white: many cameras can't read it the other way round.
  return (
    <svg
      role="img"
      aria-label="QR code for the authenticator app"
      viewBox={`0 0 ${size} ${size}`}
      shapeRendering="crispEdges"
      className="size-44 rounded-lg border border-border bg-white p-1"
    >
      <path d={path} fill="#000" />
    </svg>
  );
}

/** Shown once. The backend keeps only a hash of each. */
export function RecoveryCodes({
  codes,
  onDone,
}: {
  codes: string[];
  onDone: () => void | Promise<void>;
}) {
  const title = useRef<HTMLHeadingElement>(null);
  const [copied, setCopied] = useState<"no" | "yes" | "failed">("no");
  useEffect(() => title.current?.focus(), []);
  const text = codes.join("\n");
  const download = () => {
    const url = URL.createObjectURL(new Blob([`${text}\n`], { type: "text/plain" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "trading-harness-recovery-codes.txt";
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <section aria-label="Recovery codes" className="grid max-w-md gap-3">
      <div className="grid gap-1">
        <h3 ref={title} tabIndex={-1} className="font-medium outline-none">
          Save your recovery codes now
        </h3>
        <p className="text-xs leading-relaxed text-muted-foreground">
          If you lose your phone, each of these signs you in once in place of the code. They are not
          shown again. Keep them where you keep your passwords.
        </p>
      </div>
      <Alert variant="warning" role="status">
        <AlertTriangleIcon aria-hidden />
        <AlertDescription>
          Each code works once. Download or copy them before leaving this step.
        </AlertDescription>
      </Alert>
      <ul className="grid gap-x-6 gap-y-1.5 rounded-lg border border-border bg-background p-3.5 font-mono text-xs sm:grid-cols-2">
        {codes.map((code) => (
          <li key={code} className="tracking-wide">
            {code}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="outline"
          onClick={() => {
            navigator.clipboard.writeText(text).then(
              () => setCopied("yes"),
              () => setCopied("failed"),
            );
          }}
        >
          {copied === "yes" ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
          {copied === "yes" ? "Copied" : "Copy"}
        </Button>
        <Button size="sm" variant="outline" onClick={download}>
          <DownloadIcon aria-hidden /> Download
        </Button>
        <Button size="sm" onClick={() => void onDone()}>
          I saved them
        </Button>
      </div>
      <p role="status" className={copied === "failed" ? "text-destructive" : "sr-only"}>
        {copied === "yes" && "Copied."}
        {copied === "failed" && "The browser didn’t allow copying. Select the codes and copy them."}
      </p>
    </section>
  );
}
