import { useQuery } from "@tanstack/react-query";
import {
  CircleCheckIcon,
  CircleMinusIcon,
  CircleXIcon,
  LoaderCircleIcon,
  RefreshCwIcon,
  type LucideIcon,
} from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { useSiteCta, PageHero, WRAP } from "../kit";

const TIMEOUT_MS = 5000;

/** True only for the API's own answer: a plain web server would send the app's page with a 200. */
async function answers(): Promise<boolean> {
  const response = await fetch("/healthz", {
    cache: "no-store",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
  const body = (await response.json()) as { status?: unknown };
  return response.ok && body.status === "ok";
}

type Look = readonly [icon: LucideIcon, color: string, title: string, detail: string];

const LOOKS: Record<"sample" | "checking" | "up" | "down", Look> = {
  sample: [
    CircleMinusIcon,
    "text-muted-foreground",
    "There is no server to check",
    "This copy of the app runs on sample data in your browser.",
  ],
  checking: [
    LoaderCircleIcon,
    "text-muted-foreground animate-spin",
    "Checking the server",
    "This takes a few seconds at most.",
  ],
  up: [
    CircleCheckIcon,
    "text-up",
    "The server answers",
    "This says the app is reachable. It says nothing about how fresh the data is.",
  ],
  down: [
    CircleXIcon,
    "text-destructive",
    "The server doesn’t answer",
    "It may be restarting. Check again in a minute, or tell whoever runs it.",
  ],
};

export function PublicStatusPage() {
  const sample = import.meta.env.VITE_DATA_SOURCE === "sample";
  const { data, isError, isFetching, refetch } = useQuery({
    queryKey: ["public-health"],
    queryFn: answers,
    enabled: !sample,
    retry: false,
  });
  const { primary, signedIn } = useSiteCta();
  const state = sample ? "sample" : isFetching ? "checking" : data && !isError ? "up" : "down";
  const [Icon, color, title, detail] = LOOKS[state];
  return (
    <>
      <PageHero title="Status" lead="Whether the app’s server answers right now." />
      <div className={cn(WRAP, "py-12")}>
        <div className="grid max-w-xl gap-5 rounded-2xl border border-border bg-card p-6">
          <div role="status" className="flex items-start gap-3">
            <Icon aria-hidden className={cn("mt-1 size-6 shrink-0", color)} />
            <div>
              <p className="text-xl font-semibold">{title}</p>
              <p className="text-muted-foreground">{detail}</p>
            </div>
          </div>
          {!sample && (
            <Button
              variant="outline"
              className="h-11 justify-self-start"
              disabled={isFetching}
              onClick={() => void refetch()}
            >
              <RefreshCwIcon aria-hidden />
              Check again
            </Button>
          )}
        </div>
        <p className="mt-6 max-w-xl text-muted-foreground">
          Every part of the app, with the age of its data, shows on the status page after you sign
          in.{" "}
          {!signedIn && (
            <PlaceLink
              to={primary.to}
              className="text-foreground decoration-primary dark:text-primary"
            >
              {primary.label}
            </PlaceLink>
          )}
        </p>
      </div>
    </>
  );
}
