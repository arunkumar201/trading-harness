import { useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useId, useRef, useState } from "react";

import { useApi } from "@/api/context";
import { keys, useCustomerPlan } from "@/api/queries";
import type { Billing, Customer, CustomerPlan, Meter, Plan } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { allowance, METER_NAME, METERS, USD, UsageList } from "@/features/billing";
import { ActionResult } from "@/features/session/action-result";
import { useAdminAction } from "@/features/session/use-admin-action";

type Choice = "plan" | "none" | "own";
interface Limit {
  choice: Choice;
  value: string;
}
type Limits = Record<Meter, Limit>;

/** An operator sets the plan of one customer and limits of its own. Only numbers show here. */
export function CustomerPlanDialog({
  customer,
  onClose,
}: {
  customer: Customer;
  onClose: () => void;
}) {
  const { data, error, refetch } = useCustomerPlan(customer.slug);
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Plan and limits of {customer.name}</DialogTitle>
          <DialogDescription>
            A limit set here counts in place of the plan’s. What is there already stays. The
            customer sees the change in their activity log.
          </DialogDescription>
        </DialogHeader>
        {data ? (
          <>
            <UsageList billing={data} />
            <PlanForm slug={customer.slug} billing={data} />
          </>
        ) : error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : (
          <LoadingState label="Loading the plan" />
        )}
      </DialogContent>
    </Dialog>
  );
}

const unitOf = (meter: Meter): number => (meter === "ai_cost" ? USD : 1);

const limitsOf = (billing: Billing): Limits =>
  Object.fromEntries(
    METERS.map((meter) => {
      const found = billing.usage.find((one) => one.meter === meter);
      const limit = found?.limit ?? null;
      const choice: Choice = !found?.own_limit ? "plan" : limit === null ? "none" : "own";
      return [meter, { choice, value: limit === null ? "" : String(limit / unitOf(meter)) }];
    }),
  ) as Limits;

/** The limits to send, or the meter whose number can't be one. */
function read(limits: Limits): NonNullable<CustomerPlan["limits"]> | Meter {
  const found: NonNullable<CustomerPlan["limits"]> = {};
  for (const meter of METERS) {
    const { choice, value } = limits[meter];
    if (choice === "plan") continue;
    if (choice === "none") {
      found[meter] = null;
      continue;
    }
    const most = Number(value);
    const whole = meter === "ai_cost" || Number.isInteger(most);
    if (!value.trim() || !Number.isFinite(most) || most < 0 || !whole) return meter;
    found[meter] = Math.round(most * unitOf(meter));
  }
  return found;
}

function PlanForm({ slug, billing }: { slug: string; billing: Billing }) {
  const api = useApi();
  const queries = useQueryClient();
  const action = useAdminAction();
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();
  const [plan, setPlan] = useState<Plan["key"]>(billing.plan.key);
  const [limits, setLimits] = useState(() => limitsOf(billing));
  const [wrong, setWrong] = useState<Meter | null>(null);
  const [saved, setSaved] = useState(false);
  const plans = billing.plans.some((one) => one.key === billing.plan.key)
    ? billing.plans
    : [billing.plan, ...billing.plans];
  const chosen = plans.find((one) => one.key === plan) ?? billing.plan;

  const change = (meter: Meter, part: Partial<Limit>) => {
    setSaved(false);
    setLimits((now) => ({ ...now, [meter]: { ...now[meter], ...part } }));
  };
  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const own = read(limits);
    setWrong(typeof own === "string" ? own : null);
    if (typeof own === "string") return;
    const done = await action.run(async () => {
      const now = await api.setCustomerPlan(slug, {
        ...(plan !== billing.plan.key && { plan }),
        limits: own,
      });
      queries.setQueryData(keys.customerPlan(slug), now);
      // It may be the operator's own organisation.
      void queries.invalidateQueries({ queryKey: keys.billing });
      void queries.invalidateQueries({ queryKey: keys.platformActivity });
    });
    setSaved(done);
  };
  return (
    <>
      <form
        noValidate
        aria-label="Plan and limits"
        onSubmit={(event) => void submit(event)}
        className="grid gap-4"
      >
        {billing.provider ? (
          <div className="grid gap-1.5">
            <Label htmlFor={`${id}-plan`}>Plan</Label>
            <Select
              value={plan}
              onValueChange={(next) => {
                setSaved(false);
                setPlan(next as Plan["key"]);
              }}
            >
              <SelectTrigger id={`${id}-plan`} size="sm" className="w-56">
                <SelectValue />
              </SelectTrigger>
              <SelectContent position="popper">
                {plans.map((one) => (
                  <SelectItem key={one.key} value={one.key}>
                    {one.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            This server has no plans, so only limits can be set.
          </p>
        )}
        <fieldset className="grid gap-3">
          <legend className="mb-2 text-sm font-medium">Limits</legend>
          {METERS.map((meter) => (
            <div key={meter} className="flex flex-wrap items-center gap-2">
              <Label htmlFor={`${id}-${meter}`} className="w-44">
                {METER_NAME[meter]}
              </Label>
              <Select
                value={limits[meter].choice}
                onValueChange={(next) => change(meter, { choice: next as Choice })}
              >
                <SelectTrigger id={`${id}-${meter}`} size="sm" className="w-60">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent position="popper">
                  <SelectItem value="plan">
                    As in the plan: {allowance(meter, chosen.limits[meter])}
                  </SelectItem>
                  <SelectItem value="own">A limit of its own</SelectItem>
                  <SelectItem value="none">No limit</SelectItem>
                </SelectContent>
              </Select>
              {limits[meter].choice === "own" && (
                <Input
                  aria-label={
                    meter === "ai_cost"
                      ? "AI budget for each month, in US dollars"
                      : `Limit of ${METER_NAME[meter].toLowerCase()}`
                  }
                  aria-invalid={wrong === meter}
                  inputMode="decimal"
                  value={limits[meter].value}
                  onChange={(event) => change(meter, { value: event.target.value })}
                  className="h-8 w-28 font-mono tabular-nums"
                />
              )}
              {meter === "ai_cost" && limits[meter].choice === "own" && (
                <span className="text-xs text-muted-foreground">US dollars a month</span>
              )}
            </div>
          ))}
        </fieldset>
        {wrong && (
          <Alert variant="destructive">
            <AlertDescription>
              {METER_NAME[wrong]}: give a number of 0 or more
              {wrong === "ai_cost" ? "" : ", without a fraction"}.
            </AlertDescription>
          </Alert>
        )}
        <Button ref={button} type="submit" size="sm" disabled={action.busy} className="w-fit">
          {action.busy ? "Saving" : "Save"}
        </Button>
      </form>
      <ActionResult action={action} button={button} />
      <p role="status" className={saved ? "text-sm font-medium text-foreground" : "sr-only"}>
        {saved ? "Saved. It counts from now on." : ""}
      </p>
    </>
  );
}
