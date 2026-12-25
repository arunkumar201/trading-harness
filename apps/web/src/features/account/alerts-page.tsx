import { useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useApi } from "@/api/context";
import { keys, useAlertChoices } from "@/api/queries";
import type { AlertChoices, AlertKind } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Section } from "@/components/section";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

const WORDS: Record<AlertKind, { name: string; about: string }> = {
  stop: { name: "Trading was stopped", about: "By a person or by a check of the books." },
  account: { name: "Warnings about the account", about: "The day’s loss nears its limit." },
  price: { name: "Prices", about: "A level, a move, a jump in volume or an indicator." },
  news: { name: "News", about: "Stories and filings that an alert looks for." },
  feed: { name: "Prices stopped coming", about: "A stock that an alert watches went quiet." },
  forecast: {
    name: "Forecasts",
    about: "A forecast changed, or the reason behind one got weaker or broke.",
  },
};
const HERE = Intl.DateTimeFormat().resolvedOptions().timeZone;
const ZONES = Intl.supportedValuesOf("timeZone");
const NIGHT = { start: "22:00", end: "07:00" };

export function AlertsPage() {
  const { data, error, refetch } = useAlertChoices();
  if (!data) {
    if (error instanceof ApiError && ["unsupported", "conflict"].includes(error.code)) {
      return <EmptyState title="Nothing to choose here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading your alerts" />;
  }
  return (
    <>
      <Address choices={data} />
      <Choices choices={data} />
    </>
  );
}

function useSaved() {
  const queries = useQueryClient();
  return (saved: AlertChoices) => queries.setQueryData(keys.alertChoices, saved);
}

function Address({ choices }: { choices: AlertChoices }) {
  const api = useApi();
  const keep = useSaved();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const [asked, setAsked] = useState(false);
  const { address, confirmed, can_mail: canMail } = choices;
  const id = useId();

  const confirm = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("code") ?? "");
    await action.run(async () => keep(await api.confirmAlertCode(code)));
  };
  return (
    <Section
      title="Your e-mail address"
      about={
        <>
          <p className="break-all">{address ?? "Your account has none. An admin can add one."}</p>
          {address && !canMail && (
            <p>This server can’t send mail yet. Whoever runs it can set that up.</p>
          )}
          {address && canMail && !confirmed && (
            <p>No alert goes there until you type the code that we mail to it.</p>
          )}
        </>
      }
      aside={
        address && (
          <Badge variant={confirmed ? "secondary" : "outline"}>
            {confirmed ? "Confirmed" : "Not confirmed"}
          </Badge>
        )
      }
    >
      {address && canMail && !confirmed && (
        <div className="flex flex-wrap items-end gap-3">
          <Button
            ref={button}
            size="sm"
            variant="outline"
            disabled={action.busy}
            onClick={() =>
              void action.run(async () => {
                keep(await api.sendAlertCode());
                setAsked(true);
              })
            }
          >
            {asked ? "Mail another code" : "Mail me a code"}
          </Button>
          <form
            aria-label="Confirm your address"
            onSubmit={(event) => void confirm(event)}
            className="flex flex-wrap items-end gap-3"
          >
            <div className="grid gap-1.5">
              <Label htmlFor={id}>Code from the mail</Label>
              <Input
                id={id}
                name="code"
                required
                autoComplete="one-time-code"
                autoCapitalize="none"
                spellCheck={false}
                className="h-8 w-48 max-w-full"
              />
            </div>
            <Button type="submit" size="sm" disabled={action.busy}>
              Confirm
            </Button>
          </form>
        </div>
      )}
      <p role="status" className={asked && !confirmed ? undefined : "sr-only"}>
        {confirmed ? "" : asked && "A code is on its way. It works for an hour."}
      </p>
      <ActionResult action={action} button={button} />
    </Section>
  );
}

function Choices({ choices }: { choices: AlertChoices }) {
  const api = useApi();
  const keep = useSaved();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const [kinds, setKinds] = useState(choices.kinds);
  const [quiet, setQuiet] = useState(choices.quiet);
  const [zone, setZone] = useState(choices.time_zone);
  const [saved, setSaved] = useState(false);
  // Older names, such as Asia/Calcutta, differ between browsers and the server.
  const zones = [...new Set([zone, HERE, ...ZONES])];
  const same = quiet !== null && quiet.start === quiet.end;
  const mailed = kinds.some((one) => one.email);

  const change = (kind: AlertKind, way: "in_app" | "email", on: boolean) => {
    setSaved(false);
    setKinds(kinds.map((one) => (one.kind === kind ? { ...one, [way]: on } : one)));
  };
  const save = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSaved(false);
    const made = await action.run(async () =>
      keep(await api.saveAlertChoices({ kinds, quiet, time_zone: zone })),
    );
    setSaved(made);
  };
  return (
    <form aria-label="Your alerts" onSubmit={(event) => void save(event)} className="grid gap-4">
      <Section
        title="What reaches you"
        about="What your company set up, such as a shared mailbox, stays as it is."
      >
        <table className="w-full text-left">
          <thead className="text-xs text-muted-foreground">
            <tr>
              <th className="pb-2 font-normal">Alert</th>
              <th className="w-20 pb-2 font-normal">In the app</th>
              <th className="w-20 pb-2 font-normal">E-mail</th>
            </tr>
          </thead>
          <tbody>
            {kinds.map(({ kind, in_app: inApp, email }) => {
              const { name, about } = WORDS[kind];
              const always = choices.always_in_app.includes(kind);
              return (
                <tr key={kind} className="border-t align-top">
                  <th scope="row" className="py-2.5 pr-4 font-normal">
                    <span className="font-medium">{name}</span>
                    <span className="block text-muted-foreground">
                      {about}
                      {always && " The app always shows this."}
                    </span>
                  </th>
                  <td className="py-3">
                    <Switch
                      aria-label={`${name}, in the app`}
                      checked={inApp}
                      disabled={always}
                      onCheckedChange={(on) => change(kind, "in_app", on)}
                    />
                  </td>
                  <td className="py-3">
                    <Switch
                      aria-label={`${name}, by e-mail`}
                      checked={email}
                      onCheckedChange={(on) => change(kind, "email", on)}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {mailed && !choices.confirmed && (
          <p>No e-mail comes until your address above is confirmed.</p>
        )}
      </Section>
      <Section
        title="Quiet hours"
        about="E-mail waits, also about a stop of trading, and comes in one message afterwards. The app shows everything at once."
        aside={
          <Switch
            aria-label="Quiet hours"
            checked={quiet !== null}
            onCheckedChange={(on) => {
              setSaved(false);
              setQuiet(on ? (choices.quiet ?? NIGHT) : null);
            }}
          />
        }
      >
        <div className="flex flex-wrap items-end gap-3">
          {quiet &&
            (["start", "end"] as const).map((edge) => (
              <div key={edge} className="grid gap-1.5">
                <Label htmlFor={`${id}-${edge}`}>{edge === "start" ? "From" : "Until"}</Label>
                <Input
                  id={`${id}-${edge}`}
                  type="time"
                  required
                  value={quiet[edge]}
                  onChange={(event) => {
                    setSaved(false);
                    setQuiet({ ...quiet, [edge]: event.target.value });
                  }}
                  className="w-32"
                />
              </div>
            ))}
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-zone`}>Your time zone</Label>
            <select
              id={`${id}-zone`}
              value={zone}
              onChange={(event) => {
                setSaved(false);
                setZone(event.target.value);
              }}
              className="h-9 max-w-full min-w-0 rounded-md border bg-background px-2 outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {zones.map((name) => (
                <option key={name} value={name}>
                  {name.replaceAll("_", " ")}
                </option>
              ))}
            </select>
          </div>
        </div>
        {same && (
          <p role="alert" className="text-destructive">
            Choose an end that differs from the start.
          </p>
        )}
      </Section>
      <Button ref={button} type="submit" disabled={action.busy || same} className="w-fit">
        Save
      </Button>
      <ActionResult action={action} button={button} />
      <p role="status" className={saved ? "font-medium" : "sr-only"}>
        {saved && "Saved."}
      </p>
    </form>
  );
}
