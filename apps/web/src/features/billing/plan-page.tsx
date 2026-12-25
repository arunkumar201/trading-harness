import { useQueryState } from "nuqs";
import { AlertTriangleIcon } from "lucide-react";

import { ApiError } from "@/api/client";
import { useBilling } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { Billing } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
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
    return <LoadingState label="Loading the plan" variant="cards" />;
  }
  return (
    <div className="grid gap-5">
      <CurrentPlan billing={data} />
      {data.plans.length === 0 ? (
        <UsageList billing={data} />
      ) : (
        <Tabs value={view} onValueChange={(next) => void setView(next as typeof view)}>
          <TabsList aria-label="Plan and usage">
            <TabsTrigger value="usage">Usage</TabsTrigger>
            <TabsTrigger value="plans">Plans</TabsTrigger>
          </TabsList>
          <TabsContent value="usage" className="pt-2">
            <UsageList billing={data} />
          </TabsContent>
          <TabsContent value="plans" className="pt-2">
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
    <section aria-label="Your plan">
      <Card className="gap-3 py-5">
        <CardHeader>
          <CardTitle>
            <h2 className="text-base font-semibold tracking-tight">{plan.name}</h2>
          </CardTitle>
          <CardDescription>{plan.about}</CardDescription>
          {provider?.sample && (
            <CardAction>
              <Badge variant="sample">Sample billing, nothing is charged</Badge>
            </CardAction>
          )}
        </CardHeader>
        {(ends !== null || !provider) && (
          <CardContent className="grid gap-2">
            {ends !== null &&
              (status === "trial_ended" ? (
                <Alert variant="destructive">
                  <AlertTriangleIcon aria-hidden />
                  <AlertDescription className="tabular-nums">
                    The trial ended on {formatDate(ends)}. Nothing was deleted. Choose a plan to add
                    people and use the assistant, research, alerts and backtests again.
                  </AlertDescription>
                </Alert>
              ) : (
                <p className={cn("text-sm font-medium text-foreground tabular-nums")}>
                  The trial ends on {formatDate(ends)}.
                </p>
              ))}
            {!provider && (
              <p className="text-sm text-muted-foreground">
                {limited
                  ? "This server has no plans to buy. Whoever runs it set some limits for you."
                  : "This server has no plans to buy, so nothing here is limited."}
              </p>
            )}
          </CardContent>
        )}
      </Card>
    </section>
  );
}
