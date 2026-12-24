import { useQueryState } from "nuqs";

import { ApiError } from "@/api/client";
import { useBilling } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Billing } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

import { Plans } from "./plans";
import { VIEW_PARAM } from "./url-params";
import { UsageList } from "./usage-list";

export function PlanPage() {
  const refusal = useRefusal("admin", "Seeing the plan");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return <PlanAndUsage />;
}

function PlanAndUsage() {
  const { data, error, refetch } = useBilling();
  const [view, setView] = useQueryState("view", VIEW_PARAM);
  if (!data) {
    if (error instanceof ApiError && error.code === "unsupported") {
      return <EmptyState title="No plans here">{error.message}</EmptyState>;
    }
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the plan" />;
  }
  return (
    <div className="grid gap-4">
      <CurrentPlan billing={data} />
      {data.plans.length === 0 ? (
        <UsageList billing={data} />
      ) : (
        <Tabs value={view} onValueChange={(next) => void setView(next as typeof view)}>
          <TabsList aria-label="Plan and usage">
            <TabsTrigger value="usage">Usage</TabsTrigger>
            <TabsTrigger value="plans">Plans</TabsTrigger>
          </TabsList>
          <TabsContent value="usage">
            <UsageList billing={data} />
          </TabsContent>
          <TabsContent value="plans">
            <Plans billing={data} />
          </TabsContent>
        </Tabs>
      )}
    </div>
  );
}

function CurrentPlan({
  billing: { plan, status, trial_ends_at: ends, provider, usage },
}: {
  billing: Billing;
}) {
  const limited = usage.some((one) => one.limit !== null);
  return (
    <section
      aria-label="Your plan"
      className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 rounded-lg border bg-card p-4 sm:p-5"
    >
      <div className="grid gap-1">
        <h2 className="text-base font-semibold">{plan.name}</h2>
        <p className="text-muted-foreground">{plan.about}</p>
        {ends !== null && (
          <p className={cn("font-medium", status === "trial_ended" && "text-destructive")}>
            {status === "trial_ended"
              ? `The trial ended on ${formatDate(ends)}. Nothing was deleted. Choose a plan to add people and use the assistant, research, alerts and backtests again.`
              : `The trial ends on ${formatDate(ends)}.`}
          </p>
        )}
        {!provider && (
          <p>
            {limited
              ? "This server has no plans to buy. Whoever runs it set some limits for you."
              : "This server has no plans to buy, so nothing here is limited."}
          </p>
        )}
      </div>
      {provider?.sample && (
        <Badge className="bg-sample-fill text-sample">Sample billing, nothing is charged</Badge>
      )}
    </section>
  );
}
