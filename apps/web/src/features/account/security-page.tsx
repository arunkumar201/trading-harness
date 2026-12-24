import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useOwnAccount, useSession } from "@/api/queries";
import type { OwnAccount } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { PasswordForm } from "@/features/auth/password-form";
import { RecoveryCodes, TwoStepSetupFlow } from "@/features/auth/two-step-setup";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDate } from "@/lib/format";
import { navigate, setupAddress, signInOf } from "@/lib/route";

import { Section } from "./section";

export function SecurityPage() {
  const { data, error, refetch } = useOwnAccount();
  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No accounts here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading your account" />;
  }
  if (data.kind !== "user") return <NoAccount kind={data.kind} />;
  return (
    <>
      <Who account={data} />
      <ChangePassword account={data} />
      <TwoStep account={data} />
    </>
  );
}

function Who({ account }: { account: OwnAccount }) {
  const organisation = useSession().data?.organisation;
  const facts = [
    ["Name", account.name],
    ["Role", account.role],
    ["Added", account.created_at && formatDate(account.created_at)],
    ["Password set", account.password_set_at ? formatDate(account.password_set_at) : "not known"],
  ];
  const email = account.email ?? "none yet";
  return (
    <dl className="grid grid-cols-2 gap-x-6 gap-y-3 rounded-lg border bg-card p-4 sm:grid-cols-4 sm:p-5">
      {facts.map(([name, value]) => (
        <div key={name}>
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="font-medium break-all">{value}</dd>
        </div>
      ))}
      <div className="col-span-2 sm:col-span-4">
        <dt className="text-xs text-muted-foreground">E-mail address</dt>
        <dd className="font-medium break-all">{email}</dd>
        <dd className="text-muted-foreground">
          For links and notices about your sign-in. An admin can change it.
        </dd>
      </div>
      {organisation && (
        <div className="col-span-2 sm:col-span-4">
          <dt className="text-xs text-muted-foreground">Where you sign in</dt>
          <dd className="font-medium break-all">{location.origin + signInOf(organisation.slug)}</dd>
          {organisation.slug !== "default" && (
            <dd className="text-muted-foreground">
              The address of {organisation.name}. Keep it as a bookmark: your name only works there.
            </dd>
          )}
        </div>
      )}
    </dl>
  );
}

function NoAccount({ kind }: { kind: "owner" | "local" }) {
  const canMakeOne = useSession().data?.setup === "open";
  return (
    <Section
      title={kind === "owner" ? "You are using the owner password" : "No sign-in is set up"}
      about={
        kind === "owner"
          ? "It comes from the server’s settings, so it is changed there, and it has no second step. Keep it for emergencies and use an account of your own day to day."
          : "Anyone at this computer is an admin, and no other computer can open the app. Make an account to change that."
      }
    >
      {canMakeOne ? (
        <Button className="w-fit" onClick={() => navigate(setupAddress())}>
          Make the first admin account
        </Button>
      ) : (
        <Button className="w-fit" variant="outline" onClick={() => navigate("/account/users")}>
          See who has an account
        </Button>
      )}
    </Section>
  );
}

function ChangePassword({ account }: { account: OwnAccount }) {
  const queries = useQueryClient();
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState(false);
  const company = useSession().data?.company;
  return (
    <Section
      title="Password"
      about="Changing it signs you out everywhere but here."
      aside={
        !open && (
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              setDone(false);
              setOpen(true);
            }}
          >
            Change password
          </Button>
        )
      }
    >
      <p role="status" className={done ? undefined : "sr-only"}>
        {done && "Your password was changed. Every other session of yours has ended."}
      </p>
      {company && (
        <p className="max-w-prose text-muted-foreground">
          You came in through your company’s sign-in. If you never chose a password here, you have
          none to change: ask an admin for a link to choose one.
        </p>
      )}
      {open && (
        <div className="grid gap-2">
          {/* So that a password manager knows whose password this is. */}
          <input type="hidden" autoComplete="username" value={account.name ?? ""} readOnly />
          <PasswordForm
            currentLabel="Current password"
            focus
            onChanged={async () => {
              setOpen(false);
              setDone(true);
              await Promise.all(
                [keys.me, keys.session].map((queryKey) => queries.invalidateQueries({ queryKey })),
              );
            }}
          />
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="w-fit"
            onClick={() => setOpen(false)}
          >
            Keep the old one
          </Button>
        </div>
      )}
    </Section>
  );
}

function TwoStep({ account }: { account: OwnAccount }) {
  const queries = useQueryClient();
  const refresh = () => queries.invalidateQueries({ queryKey: keys.me });
  // The account is asked for again when the window gets the focus back, as after saving the codes
  // in a password manager. They must still be there then.
  const [saving, setSaving] = useState(false);
  if (!account.two_step || saving) {
    return (
      <Section
        title="Two-step sign-in"
        about="Ask for a code from your phone on top of the password, so that a stolen password alone opens nothing."
        aside={<Badge variant={saving ? "default" : "outline"}>{saving ? "On" : "Off"}</Badge>}
      >
        <TwoStepSetupFlow
          onTurnedOn={() => setSaving(true)}
          onDone={async () => {
            await refresh();
            setSaving(false);
          }}
        />
      </Section>
    );
  }
  return (
    <Section
      title="Two-step sign-in"
      about="A sign-in asks for the code from your authenticator app."
      aside={<Badge>On</Badge>}
    >
      <TwoStepOn account={account} onChanged={() => void refresh()} />
    </Section>
  );
}

function TwoStepOn({ account, onChanged }: { account: OwnAccount; onChanged: () => void }) {
  const api = useApi();
  const action = useAdminAction();
  const more = useRef<HTMLButtonElement>(null);
  const off = useRef<HTMLButtonElement>(null);
  const [last, setLast] = useState<"more" | "off">("more");
  const [sure, setSure] = useState(false);
  const [codes, setCodes] = useState<string[] | null>(null);
  if (codes) {
    return (
      <RecoveryCodes
        codes={codes}
        onDone={() => {
          setCodes(null);
          onChanged();
        }}
      />
    );
  }
  const left = account.recovery_codes_left;
  return (
    <div className="grid gap-3">
      <p className={left < 3 ? "text-destructive" : undefined}>
        {left === 0 ? "No recovery codes are left." : `${left} of 10 recovery codes are left.`}
        {left < 3 && " Make new ones before you need them."}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          ref={more}
          size="sm"
          variant="outline"
          disabled={action.busy}
          onClick={() => {
            setLast("more");
            void action.run(async () => setCodes(await api.newRecoveryCodes()));
          }}
        >
          Make new recovery codes
        </Button>
        <Button
          ref={off}
          size="sm"
          variant="outline"
          disabled={action.busy}
          onClick={() => {
            if (!sure) return setSure(true);
            setLast("off");
            void action.run(async () => {
              await api.endTwoStep();
              onChanged();
            });
          }}
          className={
            sure
              ? "border-destructive! bg-destructive! text-background! hover:bg-destructive/90!"
              : undefined
          }
        >
          {sure ? "Yes, turn it off" : "Turn off"}
        </Button>
        {sure && (
          <Button size="sm" variant="ghost" onClick={() => setSure(false)}>
            Keep it on
          </Button>
        )}
      </div>
      <p className="text-muted-foreground">
        {account.two_step_required
          ? "Your workspace asks everyone with your role for this. If you turn it off, to move to another phone, you set it up again at once."
          : "New codes replace the old ones. To move to another phone, turn it off and set it up again."}
      </p>
      <ActionResult action={action} button={last === "off" ? off : more} />
    </div>
  );
}
