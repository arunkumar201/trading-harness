import { useQueryClient } from "@tanstack/react-query";
import { useQueryState } from "nuqs";
import { useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys } from "@/api/queries";
import type { Billing, Plan } from "@/api/types";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";
import { cn } from "@/lib/utils";

import { CHOOSE_PARAM } from "./url-params";
import { allowance, METER_NAME, METERS } from "./words";

const priceOf = (plan: Plan): string => plan.price ?? "Price not set";

export function Plans({ billing }: { billing: Billing }) {
  const [choice, setChoice] = useQueryState("choose", CHOOSE_PARAM);
  const [done, setDone] = useState("");
  const said = useRef<HTMLParagraphElement>(null);
  const asked = billing.plans.find((plan) => plan.key === choice && plan.key !== billing.plan.key);
  return (
    <div className="grid gap-4">
      <p
        ref={said}
        tabIndex={-1}
        role="status"
        className={done ? "font-medium outline-none" : "sr-only"}
      >
        {done}
      </p>
      <ul className="grid gap-4 lg:grid-cols-3">
        {billing.plans.map((plan) => (
          <PlanCard
            key={plan.key}
            plan={plan}
            current={plan.key === billing.plan.key}
            onChoose={() => {
              setDone("");
              if (plan.key === "team" || plan.key === "business") void setChoice(plan.key);
            }}
          />
        ))}
      </ul>
      {asked && (
        <Question
          key={asked.key}
          plan={asked}
          provider={billing.provider}
          onClose={() => void setChoice(null)}
          onDone={(inForce) => {
            setDone(
              inForce
                ? `You are on the ${asked.name} plan now.`
                : `You asked for the ${asked.name} plan. It counts once the billing provider has confirmed it.`,
            );
            void setChoice(null);
            // The button that was pressed is gone.
            requestAnimationFrame(() => said.current?.focus());
          }}
        />
      )}
    </div>
  );
}

function PlanCard({
  plan,
  current,
  onChoose,
}: {
  plan: Plan;
  current: boolean;
  onChoose: () => void;
}) {
  return (
    <li
      aria-label={plan.name}
      className={cn(
        "flex min-w-0 flex-col gap-4 rounded-lg border bg-card p-4",
        current && "border-primary",
      )}
    >
      <div className="grid gap-1">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <h2 className="text-base font-semibold">{plan.name}</h2>
          {current && <Badge variant="secondary">Your plan</Badge>}
        </div>
        <p className="text-muted-foreground">{plan.about}</p>
        <p className="font-medium">
          {priceOf(plan)}
          {plan.trial_days !== null && `. Lasts ${plan.trial_days} days.`}
        </p>
      </div>
      <Allowances plan={plan} />
      {!current && plan.trial_days === null && (
        <Button variant="outline" className="mt-auto" onClick={onChoose}>
          Choose {plan.name}
        </Button>
      )}
      {!current && plan.trial_days !== null && (
        <p className="mt-auto text-muted-foreground">Only for new customers.</p>
      )}
    </li>
  );
}

function Allowances({ plan }: { plan: Plan }) {
  return (
    <dl className="grid gap-1.5">
      {METERS.map((meter) => (
        <div key={meter} className="flex justify-between gap-3">
          <dt className="text-muted-foreground">{METER_NAME[meter]}</dt>
          <dd className="text-right tabular-nums">{allowance(meter, plan.limits[meter])}</dd>
        </div>
      ))}
    </dl>
  );
}

function Question({
  plan,
  provider,
  onClose,
  onDone,
}: {
  plan: Plan;
  provider: Billing["provider"];
  onClose: () => void;
  onDone: (inForce: boolean) => void;
}) {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);

  const change = async () => {
    let inForce = false;
    const made = await action.run(async () => {
      const now = await api.changePlan(plan.key);
      inForce = now.plan.key === plan.key;
      queries.setQueryData(keys.billing, now);
    });
    if (made) onDone(inForce);
  };
  return (
    <AlertDialog open onOpenChange={(open) => !open && !action.busy && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Change to {plan.name}?</AlertDialogTitle>
          <AlertDialogDescription>
            {priceOf(plan)}. Its limits count at once for everyone, and what this month has used
            stays counted.
            {provider?.sample && " This is sample billing: nothing is charged."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Allowances plan={plan} />
        <ActionResult action={action} button={button} />
        <AlertDialogFooter>
          <AlertDialogCancel disabled={action.busy}>Go back</AlertDialogCancel>
          <Button ref={button} disabled={action.busy} onClick={() => void change()}>
            {action.busy ? "Changing" : `Change to ${plan.name}`}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
