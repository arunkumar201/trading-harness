import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, type RefObject, type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useAlertTargets } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { AlertTarget } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

type Channel = AlertTarget["channel"];
const WORDS: Record<Channel, { name: string; about: string }> = {
  email: { name: "E-mail", about: "One address, such as a shared mailbox of the desk." },
  webhook: {
    name: "Webhook",
    about: "Each alert is posted as signed JSON to an https address of yours on the internet.",
  },
  telegram: {
    name: "Telegram",
    about: "Make a bot with @BotFather, add it to your chat and write to it once.",
  },
};

export function AlertTargetsPage() {
  const refusal = useRefusal("admin", "Setting where alerts go");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return <Targets />;
}

function Targets() {
  const { data, error, refetch } = useAlertTargets();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading where alerts go" />;
  }
  return (
    <div className="grid gap-4">
      <p className="max-w-prose text-muted-foreground">
        This counts for everyone in your organisation. An alert goes to the places that are on when
        it is made, so an older alert keeps the ones it had.
      </p>
      {data.map((target) => (
        <TargetCard key={target.channel} target={target} />
      ))}
    </div>
  );
}

function TargetCard({ target }: { target: AlertTarget }) {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [said, setSaid] = useState("");
  const [signingKey, setSigningKey] = useState("");
  const [changing, setChanging] = useState(false);
  const { channel, available, set, enabled, confirmed, shown } = target;
  const { name, about } = WORDS[channel];

  const act = async (work: () => Promise<unknown>, done: string) => {
    setSaid("");
    const made = await action.run(work);
    void queries.invalidateQueries({ queryKey: keys.alertTargets });
    if (made) {
      setSaid(done);
      setChanging(false);
    }
    return made;
  };
  const save = (given: FormData) => {
    const field = (key: string) => String(given.get(key) ?? "").trim();
    if (channel === "email") {
      return act(
        () => api.setAlertEmail(field("address")),
        "A code is on its way to that address. Type it here.",
      );
    }
    if (channel === "webhook") {
      return act(async () => setSigningKey(await api.setAlertWebhook(field("url"))), "Saved.");
    }
    return act(() => api.setAlertTelegram(field("token"), field("chat")), "Saved.");
  };
  return (
    <section aria-label={name} className="grid gap-3 rounded-lg border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="grid min-w-0 gap-1">
          <h2 className="flex items-center gap-2 font-medium">
            {name}
            {set && (
              <Badge variant={enabled && confirmed ? "secondary" : "outline"}>
                {!confirmed ? "Not confirmed" : enabled ? "On" : "Off"}
              </Badge>
            )}
          </h2>
          <p className="break-all text-muted-foreground">{set ? shown : about}</p>
        </div>
        {set && (
          <div className="flex flex-wrap gap-2">
            {confirmed && (
              <>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={action.busy}
                  onClick={() => void act(() => api.testAlertTarget(channel), "It was sent.")}
                >
                  Send a test
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={action.busy}
                  onClick={() =>
                    void act(
                      () => api.switchAlertTarget(channel, !enabled),
                      enabled ? "It is off." : "It is on.",
                    )
                  }
                >
                  {enabled ? "Turn off" : "Turn on"}
                </Button>
              </>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={action.busy}
              onClick={() => setChanging(!changing)}
              aria-expanded={changing}
            >
              Change
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={action.busy}
              onClick={() => void act(() => api.removeAlertTarget(channel), "It is removed.")}
            >
              Remove
            </Button>
          </div>
        )}
      </div>
      {!available && (
        <p>
          {channel === "email"
            ? "This server can’t send mail yet. Whoever runs it can set that up."
            : "This server can’t keep such secrets yet. Whoever runs it can set that up."}
        </p>
      )}
      {set && !confirmed && (
        <Form
          label="Confirm the address"
          submit="Confirm"
          busy={action.busy}
          onSave={(given) =>
            act(() => api.confirmAlertEmail(String(given.get("code") ?? "")), "Confirmed.")
          }
        >
          <Field name="code" label="Code from the mail" autoComplete="one-time-code" />
        </Form>
      )}
      {available && (!set || changing) && (
        <Form
          label={`Set up ${name}`}
          submit="Save"
          busy={action.busy}
          button={button}
          onSave={save}
        >
          <Fields channel={channel} />
        </Form>
      )}
      <ActionResult action={action} button={button} />
      <p role="status" className={said ? "font-medium" : "sr-only"}>
        {said}
      </p>
      {signingKey && (
        <div className="grid gap-1.5 rounded-md border bg-background p-3">
          <p>
            Your receiver checks each message with this key. Copy it now, because it is shown only
            once.
          </p>
          <code className="font-mono text-xs break-all">{signingKey}</code>
          <Button size="sm" variant="ghost" className="w-fit" onClick={() => setSigningKey("")}>
            Close
          </Button>
        </div>
      )}
    </section>
  );
}

function Fields({ channel }: { channel: Channel }) {
  if (channel === "email") return <Field name="address" label="Address" type="email" />;
  if (channel === "webhook") {
    return <Field name="url" label="Address, starting with https://" type="url" />;
  }
  return (
    <>
      <Field name="token" label="Token of the bot" type="password" autoComplete="off" />
      <Field name="chat" label="Chat id, or @name of a channel" />
    </>
  );
}

function Field({
  name,
  label,
  type = "text",
  autoComplete = "off",
}: {
  name: string;
  label: string;
  type?: string;
  autoComplete?: string;
}) {
  const id = useId();
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        name={name}
        type={type}
        required
        autoComplete={autoComplete}
        autoCapitalize="none"
        spellCheck={false}
        className="h-8 w-72 max-w-full"
      />
    </div>
  );
}

/** What is typed stays in the form and nowhere else, because it can be a secret. */
function Form({
  label,
  submit,
  busy,
  button,
  onSave,
  children,
}: {
  label: string;
  submit: string;
  busy: boolean;
  button?: RefObject<HTMLButtonElement | null>;
  /** Resolves to true when it was saved. */
  onSave: (given: FormData) => Promise<boolean>;
  children: ReactNode;
}) {
  const save = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    if (await onSave(new FormData(form))) form.reset();
  };
  return (
    <form
      aria-label={label}
      onSubmit={(event) => void save(event)}
      className="flex flex-wrap items-end gap-3"
    >
      {children}
      <Button ref={button} type="submit" size="sm" disabled={busy}>
        {submit}
      </Button>
    </form>
  );
}
