import { CheckCircle2Icon, DownloadIcon, TriangleAlertIcon } from "lucide-react";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useApi } from "@/api/context";
import { useOwnAccount } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { DownloadedFile, OwnAccount } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { forgetPerson } from "@/lib/belongings";
import { saveFile } from "@/lib/download";
import { signInPath } from "@/lib/route";

import { Section } from "@/components/section";

export function OwnDataPage() {
  const api = useApi();
  const { data, error, refetch } = useOwnAccount();
  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No accounts here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading your account" variant="cards" />;
  }
  return (
    <div className="grid gap-5">
      <Section
        title="Download my data"
        about="One ZIP file that a text editor and other programs can read. A note inside says what each part is."
      >
        <Holds
          title="In the file"
          items={[
            "Your name, e-mail address, role and sign-ins",
            "Your watchlist and saved layouts",
            "Your chats, every message",
            "Your backtests, research and order drafts",
            "What the activity log says about you",
          ]}
        />
        <p className="max-w-prose text-xs text-muted-foreground">
          Your password and two-step secrets are left out, because a file is no safe place for them.
          The paper account and the alerts are shared by the workspace, so they are not in it.
        </p>
        <Download title="Download my data" make={() => api.exportOwnData()} />
      </Section>
      <CloseAccount account={data} />
    </div>
  );
}

export function ExportPage() {
  const api = useApi();
  const refusal = useRefusal("admin", "Downloading the data of the workspace");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return (
    <Section
      title="Data of this workspace"
      about="One ZIP file, to keep a copy outside the app or to move elsewhere."
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <Holds
          title="In the file"
          items={[
            "Everyone with an account, their e-mail address and role",
            "The paper account: cash, holdings, orders, fills and limits",
            "The whole activity log, with the hash of each entry",
            "Forecasts, their models, news and alerts",
          ]}
        />
        <Holds
          title="Not in the file"
          items={[
            "Passwords, two-step secrets and sessions",
            "Anyone’s chats, backtests, research or drafts. The file only counts them. Each person downloads their own",
            "Market prices, which belong to their source",
          ]}
        />
      </div>
      <Alert variant="info">
        <AlertDescription>
          The activity log stays as it is. The file holds a copy, and the download itself becomes a
          new entry in the log.
        </AlertDescription>
      </Alert>
      <p className="max-w-prose text-xs text-muted-foreground">
        This is a copy, not a backup: it can’t be loaded back into the app. Keep the file safe,
        because it names people and what they did.
      </p>
      <Download title="Download the workspace’s data" make={() => api.exportOrganisation()} />
    </Section>
  );
}

function Holds({ title, items }: { title: string; items: readonly string[] }) {
  return (
    <div className="rounded-lg border border-border bg-muted/35 p-3.5">
      <h3 className="pb-1.5 text-xs font-semibold tracking-wide text-muted-foreground">{title}</h3>
      <ul className="grid list-disc gap-1 pl-4 text-sm text-foreground">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function Download({ title, make }: { title: string; make: () => Promise<DownloadedFile> }) {
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [saved, setSaved] = useState<string | null>(null);
  return (
    <div className="grid gap-2">
      <Button
        ref={button}
        className="w-fit"
        disabled={action.busy}
        onClick={() => {
          setSaved(null);
          void action.run(async () => {
            const { name, blob } = await make();
            saveFile(name, blob);
            setSaved(name);
          });
        }}
      >
        <DownloadIcon aria-hidden />
        {action.busy ? "Making the file" : title}
      </Button>
      {saved && !action.error && (
        <Alert role="status" variant="info">
          <CheckCircle2Icon aria-hidden />
          <AlertDescription>{saved} is in your downloads.</AlertDescription>
        </Alert>
      )}
      <ActionResult action={action} button={button} />
    </div>
  );
}

function CloseAccount({ account }: { account: OwnAccount }) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  if (account.kind !== "user" || !account.name) {
    return (
      <Section
        title="Close my account"
        about="You are not signed in with an account of your own, so there is none to close."
      />
    );
  }
  const { name } = account;
  const isRight = typed.trim().toLowerCase() === name;
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!isRight) return;
    void action.run(async () => {
      await api.closeAccount(name);
      forgetPerson();
      // A new page, so that nothing of this person stays in memory.
      location.replace(`${signInPath()}?reason=closed`);
    });
  };
  return (
    <Section title="Close my account" about="This can’t be undone. Download your data first.">
      <div className="grid gap-4 sm:grid-cols-2">
        <Holds
          title="Deleted at once"
          items={[
            "Your sign-in, sessions and two-step setup",
            "Your chats, backtests, research and order drafts",
            "Your watchlist and saved layouts, also in this browser",
          ]}
        />
        <Holds
          title="Kept"
          items={[
            "The activity log, with your name in it. It is tamper-evident, so the app takes no entry out, for an admin either",
            "Paper orders and alerts, because the workspace shares them",
            "Copies in backups, until whoever runs the server deletes those",
          ]}
        />
      </div>
      {open ? (
        <form
          onSubmit={submit}
          className="grid gap-2.5 rounded-lg border border-destructive/30 bg-destructive-fill/40 p-3.5"
        >
          <Label htmlFor={id}>Type your name, {name}, to close your account</Label>
          <div className="flex flex-wrap gap-2">
            <Input
              id={id}
              className="h-9 w-56 bg-background"
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={32}
              value={typed}
              onChange={(event) => setTyped(event.target.value)}
            />
            <Button
              ref={button}
              type="submit"
              variant="destructive"
              disabled={!isRight || action.busy}
            >
              {action.busy ? "Closing" : "Close my account for good"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setOpen(false);
                setTyped("");
                action.clear();
              }}
            >
              Keep it
            </Button>
          </div>
        </form>
      ) : (
        <Button variant="outline" className="w-fit" onClick={() => setOpen(true)}>
          <TriangleAlertIcon aria-hidden />
          Close my account
        </Button>
      )}
      <ActionResult action={action} button={button} />
      <p className="text-xs text-muted-foreground">
        More in the <PlaceLink to="/legal/privacy">privacy notice</PlaceLink>.
      </p>
    </Section>
  );
}
