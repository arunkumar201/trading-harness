import { useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useSession, useTwoStepRules, useUsers } from "@/api/queries";
import type { TwoStepRule, TwoStepRules, User } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

/** From the loosest to the strictest. */
const RULES: TwoStepRule[] = ["nobody", "admins", "everyone"];
const WORDS: Record<TwoStepRule, string> = {
  nobody: "Nobody has to: each person decides",
  admins: "Every admin",
  everyone: "Everyone",
};

/** Whom the admin asks for a code from their phone, on top of the password. */
export function TwoStepRuleSection() {
  const { data: rules, error, refetch } = useTwoStepRules();
  const users = useUsers().data;
  return (
    <section
      aria-label="Who must use two-step sign-in"
      className="grid gap-4 rounded-lg border bg-card p-4 sm:p-5"
    >
      <div className="grid gap-1">
        <h2 className="font-medium">Who must use two-step sign-in</h2>
        <p className="max-w-prose text-muted-foreground">
          A sign-in then asks for a code from a phone as well as the password. It counts at once:
          someone who hasn’t set it up can do nothing else first.
        </p>
      </div>
      {rules && users ? (
        <RuleForm key={rules.company} rules={rules} users={users} />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : (
        <LoadingState label="Loading the two-step rule" rows={1} />
      )}
    </section>
  );
}

function RuleForm({ rules, users }: { rules: TwoStepRules; users: User[] }) {
  const api = useApi();
  const queries = useQueryClient();
  const id = useId();
  const me = useSession().data?.name;
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const least = RULES.indexOf(rules.server);
  const now = RULES[Math.max(least, RULES.indexOf(rules.company))] ?? rules.company;
  const [chosen, setChosen] = useState(now);
  const missing = users.filter(
    (user) =>
      !user.two_step &&
      !user.disabled &&
      (chosen === "everyone" || (chosen === "admins" && user.role === "admin")),
  );
  const mustSetUpFirst =
    RULES.indexOf(chosen) > RULES.indexOf(now) &&
    !users.some((user) => user.name === me && user.two_step);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    let answer: TwoStepRules | undefined;
    const done = await action.run(async () => {
      answer = await api.setTwoStepRule(chosen);
    });
    if (done && answer) queries.setQueryData(keys.twoStepRules, answer);
  };

  return (
    <>
      <form
        aria-label="Two-step rule"
        aria-busy={action.busy}
        onSubmit={(event) => void submit(event)}
        className="grid max-w-xl gap-3"
      >
        <div className="grid gap-1.5">
          <Label htmlFor={id}>Must use it</Label>
          <select
            id={id}
            aria-describedby={least > 0 ? `${id}-server` : undefined}
            value={chosen}
            onChange={(event) => setChosen(event.target.value as TwoStepRule)}
            className="h-9 w-full min-w-0 rounded-md border bg-background px-2 outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {RULES.slice(least).map((rule) => (
              <option key={rule} value={rule}>
                {WORDS[rule]}
              </option>
            ))}
          </select>
          {least > 0 && (
            <p id={`${id}-server`} className="text-muted-foreground">
              {rules.server === "admins"
                ? "This server asks every admin for it, so you can’t ask for less."
                : "This server asks everyone for it, so you can’t ask for less."}
            </p>
          )}
        </div>
        {chosen !== "nobody" && (
          <p>
            {missing.length === 0
              ? "All of them have set it up."
              : `Not set up yet: ${missing.map(({ name }) => name).join(", ")}.`}
          </p>
        )}
        {mustSetUpFirst && (
          <p>
            Before you ask others for it,{" "}
            <PlaceLink to="/account">set it up for your own account</PlaceLink>.
          </p>
        )}
        <Button
          ref={button}
          type="submit"
          disabled={action.busy || chosen === now || mustSetUpFirst}
          className="w-fit"
        >
          {action.busy ? "Saving" : "Save"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
    </>
  );
}
