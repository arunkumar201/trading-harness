import { useQueryClient } from "@tanstack/react-query";
import { CheckIcon, CopyIcon, ShieldAlertIcon } from "lucide-react";
import { type ReactNode, type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useCompanyLogin } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { CompanyLogin, CompanyLoginSettings } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

import { Section } from "@/components/section";

export function CompanyPage() {
  const refusal = useRefusal("admin", "Setting up the company sign-in");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return <Loaded />;
}

function Loaded() {
  const { data, error, refetch } = useCompanyLogin();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the company sign-in" />;
  }
  if (!data.available) {
    return (
      <EmptyState title="Turned off on this server">
        Whoever runs the server can turn it on with COMPANY_SIGN_IN in its settings. Names and
        passwords work as they are.
      </EmptyState>
    );
  }
  return (
    <div className="grid gap-5">
      <AtTheProvider uri={data.redirect_uri ?? ""} />
      <Settings key={data.settings?.changed_at ?? "none"} saved={data.settings} />
      {data.settings && <Remove />}
    </div>
  );
}

function AtTheProvider({ uri }: { uri: string }) {
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState(false);
  return (
    <Section
      title="1. At your provider"
      about="In Google Workspace, Okta, Microsoft Entra or another provider with OpenID Connect, add a web application with this redirect address. It then gives you the values for the next step."
    >
      <div className="grid gap-2">
        <Label htmlFor={id}>Redirect address</Label>
        <div className="flex gap-2">
          <Input
            ref={field}
            id={id}
            readOnly
            value={uri}
            onFocus={(event) => event.target.select()}
            className="h-9 font-mono text-xs"
          />
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              field.current?.select();
              navigator.clipboard?.writeText(uri).then(
                () => setCopied(true),
                () => {},
              );
            }}
          >
            {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          The provider must say that a person’s address is checked (<code>email_verified</code>). In
          Microsoft Entra, add the optional claims <code>email</code> and <code>xms_edov</code>.
        </p>
      </div>
    </Section>
  );
}

const NEW_PEOPLE = {
  "": "Nobody: an admin adds each account first",
  viewer: "They join as a viewer",
  trader: "They join as a trader",
} as const;

const NONE_SENTINEL = "none";

function Settings({ saved }: { saved: CompanyLoginSettings | null }) {
  const api = useApi();
  const queries = useQueryClient();
  const id = useId();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  // The secret stays in its field and out of React state.
  const secret = useRef<HTMLInputElement>(null);
  const [issuer, setIssuer] = useState(saved?.issuer ?? "");
  const [clientId, setClientId] = useState(saved?.client_id ?? "");
  const [label, setLabel] = useState(saved?.label ?? "");
  const [domains, setDomains] = useState(saved?.domains.join(", ") ?? "");
  const [newRole, setNewRole] = useState<keyof typeof NEW_PEOPLE>(
    saved?.new_role === "viewer" || saved?.new_role === "trader" ? saved.new_role : "",
  );
  const [enabled, setEnabled] = useState(saved?.enabled ?? true);
  const [problem, setProblem] = useState<string | null>(null);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const listed = domains
      .split(/[\s,;]+/)
      .map((one) => one.replace(/^@/, "").toLowerCase())
      .filter(Boolean);
    if (!issuer.trim() || !clientId.trim()) {
      return setProblem("Enter the issuer address and the client id.");
    }
    if (newRole && !listed.length) {
      return setProblem(
        "Name your company’s e-mail domains. Without them, anyone with an account at the provider could join.",
      );
    }
    setProblem(null);
    let answer: CompanyLogin | undefined;
    const typed = secret.current?.value;
    const done = await action.run(async () => {
      answer = await api.setCompanyLogin({
        issuer: issuer.trim(),
        client_id: clientId.trim(),
        ...(typed && { client_secret: typed }),
        label: label.trim() || "your company",
        domains: listed,
        new_role: newRole || null,
        enabled,
      });
    });
    if (done && answer) queries.setQueryData(keys.companyLogin, answer);
  };

  return (
    <Section
      title="2. Here"
      about="Saving asks the provider for its description first, so a wrong address shows at once."
      aside={
        <Badge variant={saved?.enabled ? "up" : "outline"}>
          {saved ? (saved.enabled ? "On" : "Off") : "Not set up"}
        </Badge>
      }
    >
      <form
        noValidate
        autoComplete="off"
        aria-label="Company sign-in"
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid max-w-xl gap-4"
      >
        <Field
          label="Issuer address"
          hint="Such as https://accounts.google.com"
          id={`${id}-issuer`}
        >
          <Input
            id={`${id}-issuer`}
            aria-describedby={`${id}-issuer-hint`}
            type="url"
            spellCheck={false}
            maxLength={255}
            value={issuer}
            onChange={(event) => setIssuer(event.target.value)}
          />
        </Field>
        <Field label="Client id" id={`${id}-client`}>
          <Input
            id={`${id}-client`}
            spellCheck={false}
            maxLength={255}
            value={clientId}
            onChange={(event) => setClientId(event.target.value)}
          />
        </Field>
        <Field
          label="Client secret"
          hint={
            saved?.has_secret
              ? "One is saved, and it can’t be shown. Leave this empty to keep it."
              : "It is kept encrypted and never shown again. Leave it empty if the provider gave none."
          }
          id={`${id}-secret`}
        >
          <Input
            ref={secret}
            id={`${id}-secret`}
            aria-describedby={`${id}-secret-hint`}
            type="password"
            autoComplete="new-password"
            maxLength={1024}
          />
        </Field>
        <Field
          label="Name on the button"
          hint={`The sign-in page says “Sign in with ${label.trim() || "your company"}”.`}
          id={`${id}-label`}
        >
          <Input
            id={`${id}-label`}
            aria-describedby={`${id}-label-hint`}
            maxLength={40}
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          />
        </Field>
        <Field
          label="E-mail domains of your company"
          hint="Such as example.com, example.in. Nobody with another address is connected to an account."
          id={`${id}-domains`}
        >
          <Input
            id={`${id}-domains`}
            aria-describedby={`${id}-domains-hint`}
            spellCheck={false}
            value={domains}
            onChange={(event) => setDomains(event.target.value)}
          />
        </Field>
        <Field
          label="Someone who has no account here"
          hint="Nobody becomes an admin this way. An account that exists is found by its e-mail address."
          id={`${id}-new`}
        >
          <Select
            value={newRole || NONE_SENTINEL}
            onValueChange={(value) =>
              setNewRole((value === NONE_SENTINEL ? "" : value) as keyof typeof NEW_PEOPLE)
            }
          >
            <SelectTrigger id={`${id}-new`} aria-describedby={`${id}-new-hint`} className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper">
              {Object.entries(NEW_PEOPLE).map(([value, words]) => (
                <SelectItem key={value || NONE_SENTINEL} value={value || NONE_SENTINEL}>
                  {words}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
        <div className="flex items-center gap-2.5 pt-1">
          <Switch id={`${id}-on`} checked={enabled} onCheckedChange={setEnabled} />
          <Label htmlFor={`${id}-on`}>Show it on the sign-in page</Label>
        </div>
        {problem && (
          <Alert variant="destructive">
            <ShieldAlertIcon aria-hidden />
            <AlertDescription>{problem}</AlertDescription>
          </Alert>
        )}
        <Button ref={button} type="submit" disabled={action.busy} className="w-fit">
          {action.busy ? "Asking the provider" : "Save"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
      <p className="max-w-prose text-xs text-muted-foreground">
        Passwords keep working, so that you get in when the provider is down. Someone who leaves the
        company can still use theirs: turn the account off here too. Two-step sign-in is asked for
        as before.
      </p>
    </Section>
  );
}

function Field({
  label,
  hint,
  id,
  children,
}: {
  label: string;
  hint?: string;
  id: string;
  children: ReactNode;
}) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint && (
        <p id={`${id}-hint`} className="text-xs break-words text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

function Remove() {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [sure, setSure] = useState(false);
  return (
    <Section
      title="Remove it"
      about="The settings and who is who at the provider are deleted. The accounts stay. Someone who joined through the provider has no password yet, and needs a link for one."
    >
      <div className="flex flex-wrap gap-2">
        <Button
          ref={button}
          size="sm"
          variant={sure ? "destructive" : "outline"}
          disabled={action.busy}
          onClick={() => {
            if (!sure) return setSure(true);
            void action.run(async () => {
              await api.removeCompanyLogin();
              await queries.invalidateQueries({ queryKey: keys.companyLogin });
            });
          }}
        >
          {sure ? "Yes, remove it" : "Remove the company sign-in"}
        </Button>
        {sure && (
          <Button size="sm" variant="ghost" onClick={() => setSure(false)}>
            Keep it
          </Button>
        )}
      </div>
      <ActionResult action={action} button={button} />
    </Section>
  );
}
