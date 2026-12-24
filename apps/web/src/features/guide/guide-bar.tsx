import { ListChecksIcon, XIcon } from "lucide-react";

import { useGuide, useHideGuide } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";

import { countSteps, STEPS } from "./steps";

/** One line over the workspace until the first steps are done, or the person closes it. */
export function GuideBar() {
  const { data } = useGuide();
  const hide = useHideGuide();
  if (!data || data.hidden) return null;
  const { all, done, next } = countSteps(data);
  if (!next) return null;
  return (
    <section
      aria-label="First steps"
      className="flex shrink-0 items-center gap-x-3 border-b bg-secondary px-3 py-1 text-xs text-secondary-foreground"
    >
      <ListChecksIcon aria-hidden className="size-4 shrink-0" />
      <p className="min-w-0 truncate">
        <span className="font-medium">
          First steps, {done} of {all} done.
        </span>{" "}
        <span className="max-sm:sr-only">Next: {STEPS[next].title}.</span>
      </p>
      <PlaceLink to="/start" className="shrink-0 font-medium">
        Show me
      </PlaceLink>
      <Button
        size="icon-xs"
        variant="ghost"
        className="ml-auto"
        aria-label="Close the first steps"
        title="Close. They stay under Help."
        disabled={hide.isPending}
        onClick={() => hide.mutate(true)}
      >
        <XIcon aria-hidden />
      </Button>
    </section>
  );
}
