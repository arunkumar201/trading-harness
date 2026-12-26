import { type ReactNode, type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import type { Integration, IntegrationChange, IntegrationTestResult } from "@/api/types";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { actorWords } from "@/features/audit/action-words";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { formatDateTime } from "@/lib/format";

import { changedSettings, draftOf, problemOf } from "./settings";
import { SettingsFields } from "./settings-fields";
import { StateBadge } from "./state-badge";

const PROCESS = { api: "App and chat", worker: "Background jobs", market: "Live prices" } as const;

interface Props {
  integration: Integration;
  onClose: () => void;
}

/** One integration: its switch, its settings, what `.env` lacks, its health and its licence. */
export function IntegrationDrawer({ integration: listed, onClose }: Props) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const pressed = useRef<HTMLButtonElement | null>(null);
  /** What the form started from. The backend refuses a change of an older one. */
  const [base, setBase] = useState(listed);
  const [draft, setDraft] = useState(() => draftOf(listed));
  const [test, setTest] = useState<IntegrationTestResult | null>(null);
  const [asks, setAsks] = useState<"off" | "on anyway" | null>(null);
  const [done, setDone] = useState("");

  // The answer to a change is newer than the list until that is read again.
  const integration = listed.revision < base.revision ? base : listed;
  const { title, adds, env, processes } = integration;
  const changed = changedSettings(base, draft);
  const isChanged = Object.keys(changed).length > 0;
  const hasProblem = base.fields.some((field) => problemOf(field, draft[field.name] ?? ""));
  const isOutdated = base.revision !== integration.revision;

  const start = (from: Integration) => {
    setBase(from);
    setDraft(draftOf(from));
    setTest(null);
    setAsks(null);
    action.clear();
  };
  const save = async (change: Omit<IntegrationChange, "revision">, words: string) => {
    setDone("");
    let saved = base;
    const made = await action.run(async () => {
      saved = await api.changeIntegration(integration.id, { revision: base.revision, ...change });
    });
    if (!made) return;
    start(saved);
    setDone(words);
  };
  const ask = async (): Promise<IntegrationTestResult | null> => {
    let answer: IntegrationTestResult | null = null;
    setTest(null);
    setDone("");
    const asked = await action.run(async () => {
      answer = await api.testIntegration(integration.id, changed);
    });
    if (asked) setTest(answer);
    return answer;
  };
  const withSettings = isChanged ? { settings: changed } : {};
  const turnOn = async () => {
    const answer = await ask();
    if (!answer) return;
    if (answer.ok) await save({ enabled: true, ...withSettings }, `${title} was turned on.`);
    else setAsks("on anyway");
  };
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (isChanged && !hasProblem) void save({ settings: changed }, "Saved.");
  };
  /** Its button gets the keyboard back after someone had to sign in again. */
  const press = (work: () => unknown) => (event: { currentTarget: HTMLButtonElement }) => {
    pressed.current = event.currentTarget;
    void work();
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="top-0 right-0 left-auto flex h-dvh max-w-full translate-x-0 translate-y-0 flex-col gap-0 rounded-none p-0 sm:max-w-md">
        <DialogHeader className="shrink-0 border-b p-4 pr-10 text-left">
          <div className="flex flex-wrap items-center gap-2">
            <DialogTitle className="text-base">{title}</DialogTitle>
            <StateBadge state={integration.state} />
          </div>
          <DialogDescription>{integration.summary}</DialogDescription>
        </DialogHeader>
        <div className="grid min-h-0 flex-1 content-start gap-5 overflow-y-auto p-4 text-sm">
          <div className="grid gap-2">
            <p className="text-muted-foreground">{integration.detail}</p>
            <div className="flex flex-wrap gap-2">
              {integration.enabled ? (
                <Button
                  size="sm"
                  variant="outline"
                  disabled={action.busy}
                  onClick={press(() => setAsks("off"))}
                >
                  Turn off
                </Button>
              ) : (
                <Button size="sm" disabled={action.busy || hasProblem} onClick={press(turnOn)}>
                  Test and turn on
                </Button>
              )}
              <Button
                size="sm"
                variant="outline"
                disabled={action.busy || hasProblem}
                onClick={press(ask)}
              >
                Test connection
              </Button>
            </div>
            <p role="status" className={test || done || action.busy ? undefined : "sr-only"}>
              {action.busy && "Working"}
              {!action.busy &&
                test &&
                `${test.ok ? "It works." : "The test failed."} ${test.detail}`}{" "}
              {done}
            </p>
            {asks === "on anyway" && (
              <Question
                words="You can turn it on now and finish its setup later."
                button="Turn on anyway"
                disabled={action.busy}
                onYes={press(() =>
                  save({ enabled: true, ...withSettings }, `${title} was turned on.`),
                )}
                onNo={() => setAsks(null)}
              />
            )}
            {asks === "off" && (
              <Question
                words="This stops:"
                button="Turn it off"
                disabled={action.busy}
                onYes={press(() => save({ enabled: false }, `${title} was turned off.`))}
                onNo={() => setAsks(null)}
              >
                <Lines items={adds} />
              </Question>
            )}
            <ActionResult action={action} button={pressed} />
            {isOutdated && !action.busy && (
              <div className="flex flex-wrap items-center gap-2 rounded-md border p-2">
                <span>Someone changed this meanwhile.</span>
                <Button size="xs" variant="outline" onClick={() => start(integration)}>
                  Load the newest
                </Button>
              </div>
            )}
          </div>

          {base.fields.length > 0 && (
            <form
              noValidate
              aria-labelledby={`${id}-settings`}
              onSubmit={submit}
              className="grid gap-3"
            >
              <h3 id={`${id}-settings`} className="font-medium">
                Settings
              </h3>
              <SettingsFields
                fields={base.fields}
                draft={draft}
                disabled={action.busy}
                onChange={(name, value) => setDraft((now) => ({ ...now, [name]: value }))}
              />
              <Button
                type="submit"
                size="sm"
                className="justify-self-start"
                disabled={action.busy || !isChanged || hasProblem}
                onClick={(event) => {
                  pressed.current = event.currentTarget;
                }}
              >
                Save settings
              </Button>
            </form>
          )}

          {env.length > 0 && (
            <Part title="Keys and addresses">
              <p className="text-muted-foreground">
                They stay in .env on the server and are never shown here.
              </p>
              <ul className="grid gap-1">
                {env.map(({ name, label, required, set }) => (
                  <li key={name} className="flex flex-wrap items-baseline justify-between gap-x-3">
                    <span>
                      {label} <code className="text-xs text-muted-foreground">{name}</code>
                    </span>
                    <span
                      className={!set && required ? "text-destructive" : "text-muted-foreground"}
                    >
                      {set ? "Set" : required ? "Missing" : "Not set, optional"}
                    </span>
                  </li>
                ))}
              </ul>
              {integration.setup && <p>{integration.setup}</p>}
            </Part>
          )}

          <Part title="Health">
            <ul className="grid gap-2">
              {processes.map(({ process, state, detail, checked_at }) => (
                <li key={process} className="grid gap-0.5">
                  <span className="flex items-center justify-between gap-2">
                    {PROCESS[process]}
                    <StateBadge state={state} />
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {detail}
                    {checked_at && ` Checked ${formatDateTime(checked_at, { zoneName: true })}.`}
                  </span>
                </li>
              ))}
            </ul>
          </Part>
          <Part title="What it adds">
            <Lines items={adds} />
          </Part>
          <Part title="Licence and data terms">
            <p className="text-muted-foreground">{integration.licence}</p>
          </Part>
          {integration.updated_by && integration.updated_at && (
            <p className="text-xs text-muted-foreground">
              Last changed by {actorWords(integration.updated_by)},{" "}
              {formatDateTime(integration.updated_at, { zoneName: true })}. The Activity panel has
              every change.
            </p>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

const Part = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="grid gap-1.5">
    <h3 className="font-medium">{title}</h3>
    {children}
  </section>
);

const Lines = ({ items }: { items: readonly string[] }) => (
  <ul className="grid list-disc gap-0.5 pl-4 text-muted-foreground">
    {items.map((item) => (
      <li key={item}>{item}</li>
    ))}
  </ul>
);

interface QuestionProps {
  words: string;
  button: string;
  disabled: boolean;
  onYes: (event: { currentTarget: HTMLButtonElement }) => void;
  onNo: () => void;
  children?: ReactNode;
}

function Question({ words, button, disabled, onYes, onNo, children }: QuestionProps) {
  return (
    <div role="group" aria-label={button} className="grid gap-2 rounded-md border p-3">
      <p>{words}</p>
      {children}
      <div className="flex gap-2">
        <Button size="sm" disabled={disabled} onClick={onYes}>
          {button}
        </Button>
        <Button size="sm" variant="ghost" disabled={disabled} onClick={onNo}>
          Go back
        </Button>
      </div>
    </div>
  );
}
