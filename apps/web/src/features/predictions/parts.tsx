import { ChevronRightIcon } from "lucide-react";
import { type ReactNode, useId, useState } from "react";

import { ApiError, errorMessage, isNoPrices } from "@/api/client";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/** One block of the view: a thin bar with its title, then what it says. */
export function Section({
  title,
  label = title,
  sample = false,
  aside,
  children,
}: {
  title: string;
  /** What a screen reader calls it, when the title alone doesn't say which stock. */
  label?: string;
  /** Marks this block alone. The panel marks itself when all of it is sample data. */
  sample?: boolean;
  aside?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={label} className="border-b">
      <div className="flex min-h-7 flex-wrap items-center gap-x-2 border-b bg-muted px-2.5 py-0.5">
        <h3 className="text-xs font-semibold">{title}</h3>
        {sample && <SampleBadge label="Sample" />}
        {aside && (
          <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            {aside}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-2 px-2.5 py-2">{children}</div>
    </section>
  );
}

interface Query {
  data: unknown;
  error: Error | null;
  isRefetchError: boolean;
  refetch: () => unknown;
}

/** What a block shows in place of its content, or above old content when a refresh failed. */
export function QueryNote({
  query: { data, error, isRefetchError, refetch },
  what,
  rows = 2,
}: {
  query: Query;
  /** For a sentence: "the technical reading". */
  what: string;
  rows?: number;
}) {
  if (!error || (data !== undefined && !isRefetchError)) {
    if (data !== undefined) return null;
    return (
      <div role="status" className="flex flex-col gap-1.5">
        <span className="sr-only">Loading {what}</span>
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} className="h-4 w-full last:w-2/3" />
        ))}
      </div>
    );
  }
  if (isNoPrices(error)) {
    return <p className="text-muted-foreground">No daily prices loaded yet.</p>;
  }
  // An older backend. Nothing failed, so it is not dressed as a failure.
  if (error instanceof ApiError && error.status === 404) {
    return <p className="text-muted-foreground">This server doesn&apos;t have {what} yet.</p>;
  }
  return (
    <div role="alert" className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <p className="min-w-0 break-words text-destructive">
        {data === undefined ? "" : `Couldn't refresh ${what}. This is the last answer. `}
        {errorMessage(error)}
      </p>
      <Button size="xs" variant="outline" onClick={() => void refetch()}>
        Try again <span className="sr-only">to load {what}</span>
      </Button>
    </div>
  );
}

/** Detail for whoever asks for it. The content is made, and so its data asked for, once it is open. */
export function More({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <div>
      <Button
        size="xs"
        variant="ghost"
        className="-ml-1.5 text-muted-foreground"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen(!open)}
      >
        <ChevronRightIcon aria-hidden className={cn("transition-transform", open && "rotate-90")} />
        {title}
      </Button>
      {open && (
        <div id={id} className="pt-1">
          {children}
        </div>
      )}
    </div>
  );
}

export function Figure({
  label,
  value,
  className,
}: {
  label: string;
  value: ReactNode;
  className?: string | undefined;
}) {
  return (
    <div className="flex min-w-0 flex-col justify-between">
      <dt className="text-2xs text-muted-foreground">{label}</dt>
      <dd className={cn("font-medium break-words", className)}>{value}</dd>
    </div>
  );
}
