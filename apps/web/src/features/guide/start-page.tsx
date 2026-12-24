import { CircleCheckIcon, CircleIcon } from "lucide-react";

import { errorMessage } from "@/api/client";
import { useGuide, useHideGuide, useSession } from "@/api/queries";
import type { GuideStep } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { navigate, setupAddress } from "@/lib/route";

import { countSteps, STEPS } from "./steps";

export function StartPage() {
  const { data, error, refetch } = useGuide();
  const hide = useHideGuide();
  const role = useSession().data?.role;
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the first steps" />;
  }
  const { all, done } = countSteps(data);
  if (all === 0) {
    return (
      <EmptyState title="Nothing to set up">
        The sample runs in this browser and is ready to use.
      </EmptyState>
    );
  }
  return (
    <div className="grid gap-6">
      <div className="grid gap-2">
        <p role="status" className="font-medium">
          {done === all ? "All done." : `${done} of ${all} done.`}
        </p>
        <progress
          aria-label="First steps done"
          className="h-1.5 w-full max-w-sm overflow-hidden rounded-full bg-muted [&::-moz-progress-bar]:bg-primary [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:bg-primary"
          value={done}
          max={all}
        />
      </div>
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
      <div className="grid gap-1">
        <Button
          variant="outline"
          className="w-fit"
          disabled={hide.isPending}
          onClick={() => hide.mutate(!data.hidden)}
        >
          {data.hidden ? "Remind me in the workspace" : "Stop reminding me in the workspace"}
        </Button>
        {hide.error && (
          <p role="alert" className="text-destructive">
            {errorMessage(hide.error)}
          </p>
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
  return (
    <section aria-label={title} className="rounded-lg border bg-card">
      <div className="border-b p-4">
        <h2 className="font-medium">{title}</h2>
        <p className="text-muted-foreground">{about}</p>
      </div>
      <ol className="divide-y">
        {steps.map((step) => (
          <Step key={step.key} step={step} />
        ))}
      </ol>
    </section>
  );
}

function Step({ step: { key, done } }: { step: GuideStep }) {
  const { title, why, action, to, optional } = STEPS[key];
  const canSetUp = useSession().data?.setup === "open";
  const Icon = done ? CircleCheckIcon : CircleIcon;
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-2 p-4">
      <Icon
        aria-hidden
        className={done ? "size-5 shrink-0 text-primary" : "size-5 shrink-0 text-muted-foreground"}
      />
      <div className="min-w-0 flex-1 basis-56">
        <h3 className="flex flex-wrap items-center gap-2 font-medium">
          {title}
          {optional && <Badge variant="outline">Optional</Badge>}
          <span className="sr-only">{done ? "(done)" : "(not done yet)"}</span>
        </h3>
        <p className="text-muted-foreground">{why}</p>
      </div>
      {done ? (
        <span aria-hidden className="text-muted-foreground">
          Done
        </span>
      ) : (
        <Button
          size="sm"
          variant="outline"
          onClick={() => navigate(key === "admin" && canSetUp ? setupAddress() : to)}
        >
          {action}
        </Button>
      )}
    </li>
  );
}
