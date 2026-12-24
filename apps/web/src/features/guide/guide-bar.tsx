import { ArrowRightIcon, ListChecksIcon, XIcon } from "lucide-react";

import { useGuide, useHideGuide, useSession } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { navigate, setupAddress } from "@/lib/route";

import { countSteps, STEPS } from "./steps";

/** Compact progress strip over the workspace until the first steps are done or dismissed. */
export function GuideBar() {
  const { data } = useGuide();
  const hide = useHideGuide();
  const canSetUp = useSession().data?.setup === "open";
  if (!data || data.hidden) return null;
  const { all, done, next } = countSteps(data);
  if (!next) return null;
  const pct = all > 0 ? Math.round((done / all) * 100) : 0;
  const nextStep = STEPS[next];
  const nextTarget = next === "admin" && canSetUp ? setupAddress() : nextStep.to;

  return (
    <section
      aria-label="First steps"
      className="flex h-7 shrink-0 items-center gap-x-3 border-b border-border bg-secondary/80 px-3 text-xs text-secondary-foreground"
    >
      <ListChecksIcon aria-hidden className="size-3.5 shrink-0 text-primary" />
      <Progress
        aria-hidden
        value={pct}
        className="hidden h-1.5 w-20 shrink-0 bg-background/70 md:block"
      />
      <p className="min-w-0 truncate tabular-nums">
        <span className="font-medium">
          First steps, {done} of {all} done.
        </span>{" "}
        <span className="max-sm:sr-only">Next: {nextStep.title}.</span>
      </p>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        <Button
          size="xs"
          variant="outline"
          className="hidden h-5 sm:inline-flex"
          onClick={() => navigate(nextTarget)}
        >
          {nextStep.action}
          <ArrowRightIcon aria-hidden />
        </Button>
        <PlaceLink to="/start" className="shrink-0 font-medium">
          Show me
        </PlaceLink>
        <Button
          size="icon-xs"
          variant="ghost"
          aria-label="Close the first steps"
          title="Close. They stay under Help."
          disabled={hide.isPending}
          onClick={() => hide.mutate(true)}
        >
          <XIcon aria-hidden />
        </Button>
      </div>
    </section>
  );
}
