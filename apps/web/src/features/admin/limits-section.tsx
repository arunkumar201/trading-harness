import { type SubmitEvent, useId, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useApi } from "@/api/context";
import { useLimits } from "@/api/queries";
import type { LimitSet } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { labelOf } from "@/lib/instrument";
import { cn } from "@/lib/utils";

import { ActionResult } from "@/features/session/action-result";
import {
  changedFields,
  LIMIT_FIELDS,
  limitLabel,
  limitProblem,
  limitTexts,
  type LimitTexts,
  withChanges,
} from "./limit-fields";
import { useAdminAction } from "@/features/session/use-admin-action";

export function LimitsSection() {
  const { data, error, refetch } = useLimits();
  return (
    <section aria-label="Risk limits" className="@container @3xl:overflow-y-auto">
      <div className="flex min-h-11 items-center justify-between gap-2 border-b border-border px-4 py-2">
        <h3 className="text-sm font-semibold text-foreground">Risk limits</h3>
        {data && (
          <Badge variant="outline" className="tabular-nums">
            Version {data.version}
          </Badge>
        )}
      </div>
      {data ? (
        <LimitsForm start={data} reload={async () => (await refetch()).data} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading risk limits" />
      )}
    </section>
  );
}

interface FormProps {
  start: LimitSet;
  reload: () => Promise<LimitSet | undefined>;
}

function LimitsForm({ start, reload }: FormProps) {
  const api = useApi();
  const id = useId();
  const action = useAdminAction();
  const form = useRef<HTMLFormElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  /** The limits that the texts were made from. The backend refuses a change of an older version. */
  const [base, setBase] = useState(start);
  const [texts, setTexts] = useState<LimitTexts>(() => limitTexts(start));
  const [reason, setReason] = useState("");
  const [checked, setChecked] = useState(false);
  const [done, setDone] = useState("");
  const changed = changedFields(base, texts);
  const before = limitTexts(base);
  // Fields that nobody touched are the backend's own values, and not for this form to judge.
  const problemOf = (field: (typeof changed)[number]) =>
    changed.includes(field) ? limitProblem(field, texts[field].trim()) : null;
  const outdated = action.error instanceof ApiError && action.error.status === 409;

  const startFrom = (limits: LimitSet) => {
    setBase(limits);
    setTexts(limitTexts(limits));
    setChecked(false);
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setDone("");
    if (!changed.length) return setDone("Nothing to save: no limit is different.");
    if (changed.some(problemOf) || !reason.trim()) {
      setChecked(true);
      // After the messages are drawn, so the first marked field is the right one.
      requestAnimationFrame(() =>
        form.current?.querySelector<HTMLInputElement>("[aria-invalid=true]")?.focus(),
      );
      return;
    }
    let saved = base;
    const made = await action.run(async () => {
      saved = await api.setLimits(withChanges(base, texts), reason.trim());
    });
    if (!made) return;
    startFrom(saved);
    setReason("");
    setDone(`Saved. These are the limits of version ${saved.version}.`);
  };

  const loadNew = async () => {
    const limits = await reload();
    if (!limits) return;
    startFrom(limits);
    action.clear();
    setDone(`Loaded version ${limits.version}. Make your change again.`);
    button.current?.focus();
  };

  const exceptions = Object.keys(base.instrument_rules);
  const reasonMissing = checked && !reason.trim();
  return (
    <div className="grid gap-3.5 p-4">
      <p className="text-xs text-muted-foreground tabular-nums">
        Version {base.version}. Every paper order is checked against these.
        {exceptions.length > 0 &&
          ` These stocks have rules of their own, which stay as they are: ${exceptions.map(labelOf).join(", ")}.`}
      </p>
      <form
        ref={form}
        noValidate
        aria-label="Change risk limits"
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid gap-3.5"
      >
        <div className="grid items-start gap-x-4 gap-y-2.5 @sm:grid-cols-2">
          {LIMIT_FIELDS.map((field) => {
            const problem = checked ? problemOf(field) : null;
            const isChanged = changed.includes(field);
            const notes = [
              problem && `${id}-${field}-error`,
              isChanged && `${id}-${field}-before`,
            ].filter(Boolean);
            return (
              <div key={field} className="grid gap-1">
                <Label htmlFor={`${id}-${field}`} className="text-xs text-muted-foreground">
                  {limitLabel(field)}
                </Label>
                <Input
                  id={`${id}-${field}`}
                  inputMode="decimal"
                  autoComplete="off"
                  className={cn(
                    "h-8 px-2.5 font-mono text-xs tabular-nums",
                    isChanged && "border-primary/60",
                  )}
                  readOnly={action.busy}
                  value={texts[field]}
                  onChange={(event) => setTexts({ ...texts, [field]: event.target.value })}
                  aria-invalid={problem ? true : undefined}
                  aria-describedby={notes.join(" ") || undefined}
                />
                {isChanged && (
                  <p
                    id={`${id}-${field}-before`}
                    className="text-xs font-medium text-primary tabular-nums"
                  >
                    Changed, was {before[field]}
                  </p>
                )}
                {problem && (
                  <p id={`${id}-${field}-error`} className="text-xs text-destructive">
                    {problem}
                  </p>
                )}
              </div>
            );
          })}
        </div>
        <div className="grid gap-1">
          <Label htmlFor={`${id}-reason`} className="text-xs text-muted-foreground">
            Reason, kept in the audit log
          </Label>
          <Input
            id={`${id}-reason`}
            autoComplete="off"
            maxLength={200}
            className="h-8 px-2.5 text-xs"
            readOnly={action.busy}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            aria-invalid={reasonMissing || undefined}
            aria-describedby={reasonMissing ? `${id}-reason-error` : undefined}
          />
          {reasonMissing && (
            <p id={`${id}-reason-error`} className="text-xs text-destructive">
              Say why, so that others can follow it later.
            </p>
          )}
        </div>
        {/* Above the button, since the panel often ends right under it. */}
        <p role="status" className={done ? "text-xs font-medium text-foreground" : "sr-only"}>
          {done}
        </p>
        <Button ref={button} type="submit" size="sm" disabled={action.busy} className="w-fit">
          {action.busy ? "Saving" : "Save limits"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
      {outdated && (
        <Button size="sm" variant="outline" className="w-fit" onClick={() => void loadNew()}>
          Load the new limits
        </Button>
      )}
    </div>
  );
}
