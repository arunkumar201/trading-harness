import { ArrowRightIcon, CheckCircle2Icon, CircleDashedIcon, ShieldAlertIcon } from "lucide-react";

import { errorMessage } from "@/api/client";
import { useGuide, useHideGuide, useSession } from "@/api/queries";
import type { GuideStep, Role } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { navigate, setupAddress } from "@/lib/route";
import { cn } from "@/lib/utils";

import { countSteps, STEPS } from "./steps";

const ROLE_SUMMARY: Record<Role, { label: string; note: string }> = {
  admin: {
    label: "Workspace setup",
    note: "You have admin access: workspace steps apply to everyone, and personal steps belong to your account.",
  },
  trader: {
    label: "Personal activation",
    note: "Activate your personal workspace: watchlists, AI assistant, backtests, and your first paper order.",
  },
  viewer: {
    label: "Viewer overview",
    note: "Your role is read-only. Follow these steps to explore shared market views and watchlists.",
  },
};

export function StartPage() {
  const { data, error, refetch } = useGuide();
  const hide = useHideGuide();
  const role = useSession().data?.role;
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the first steps" variant="cards" />;
  }
  const { all, done } = countSteps(data);
  if (all === 0) {
    return (
      <EmptyState title="Nothing to set up">
        The sample runs in this browser and is ready to use.
      </EmptyState>
    );
  }
  const pct = all > 0 ? Math.round((done / all) * 100) : 0;
  const roleMeta = role ? ROLE_SUMMARY[role] : null;

  return (
    <div className="grid gap-6">
      <Card className="gap-4 py-5">
        <CardHeader>
          <CardTitle className="flex flex-wrap items-center gap-2">
            <span role="status" className="tabular-nums">
              {done === all ? "All done." : `${done} of ${all} done.`}
            </span>
          </CardTitle>
          {roleMeta && <CardDescription>{roleMeta.note}</CardDescription>}
          <CardAction>
            <div className="flex items-center gap-2">
              {roleMeta && <Badge variant="secondary">{roleMeta.label}</Badge>}
              <Badge variant={done === all ? "up" : "outline"} className="tabular-nums">
                {pct}%
              </Badge>
            </div>
          </CardAction>
        </CardHeader>
        <CardContent className="grid gap-2">
          <Progress
            aria-label="First steps done"
            aria-valuetext={`${done} of ${all} done`}
            value={pct}
            indicatorClassName={done === all ? "bg-up" : undefined}
            className="h-2"
          />
        </CardContent>
      </Card>

      {data.workspace.length > 0 && (
        <Steps
          title="Set up the workspace"
          about="For admins. It counts for everyone here."
          steps={data.workspace}
        />
      )}

      <Steps
        title="Find your way"
        about={
          role === "viewer"
            ? "Your role is for reading. It changes nothing that others share. An admin can give you another role."
            : "These are yours alone."
        }
        steps={data.you}
      />

      <div className="grid gap-2">
        <Button
          variant="outline"
          className="w-fit"
          disabled={hide.isPending}
          onClick={() => hide.mutate(!data.hidden)}
        >
          {data.hidden ? "Remind me in the workspace" : "Stop reminding me in the workspace"}
        </Button>
        {hide.error && (
          <Alert variant="destructive">
            <ShieldAlertIcon aria-hidden />
            <AlertTitle>Could not update preference</AlertTitle>
            <AlertDescription>{errorMessage(hide.error)}</AlertDescription>
          </Alert>
        )}
      </div>
    </div>
  );
}

function Steps({
  title,
  about,
  steps,
}: {
  title: string;
  about: string;
  steps: readonly GuideStep[];
}) {
  const required = steps.filter(({ key }) => !STEPS[key].optional);
  const completedRequired = required.filter(({ done }) => done).length;

  return (
    <section aria-label={title}>
      <Card className="gap-0 overflow-hidden py-0">
        <CardHeader className="border-b border-border py-4">
          <CardTitle>
            <h2 className="text-base font-semibold">{title}</h2>
          </CardTitle>
          <CardDescription>{about}</CardDescription>
          {required.length > 0 && (
            <CardAction>
              <Badge variant="outline" className="tabular-nums">
                {completedRequired} / {required.length}
              </Badge>
            </CardAction>
          )}
        </CardHeader>
        <CardContent className="px-0">
          <ol className="divide-y divide-border">
            {steps.map((step) => (
              <Step key={step.key} step={step} />
            ))}
          </ol>
        </CardContent>
      </Card>
    </section>
  );
}

function Step({ step: { key, done } }: { step: GuideStep }) {
  const { title, why, action, to, optional } = STEPS[key];
  const canSetUp = useSession().data?.setup === "open";
  const Icon = done ? CheckCircle2Icon : CircleDashedIcon;

  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2.5 px-5 py-4">
      <Icon
        aria-hidden
        className={cn("size-5 shrink-0", done ? "text-up" : "text-muted-foreground")}
      />
      <div className="min-w-0 flex-1 basis-56 space-y-0.5">
        <h3 className="flex flex-wrap items-center gap-2 font-medium text-foreground">
          {title}
          {optional && <Badge variant="outline">Optional</Badge>}
          <span className="sr-only">{done ? "(done)" : "(not done yet)"}</span>
        </h3>
        <p className="text-sm text-muted-foreground">{why}</p>
      </div>
      {done ? (
        <Badge aria-hidden variant="up">
          Done
        </Badge>
      ) : (
        <Button
          size="sm"
          variant="outline"
          onClick={() => navigate(key === "admin" && canSetUp ? setupAddress() : to)}
        >
          {action}
          <ArrowRightIcon aria-hidden />
        </Button>
      )}
    </li>
  );
}
