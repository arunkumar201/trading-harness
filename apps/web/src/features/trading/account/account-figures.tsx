import { isNoPrices } from "@/api/client";
import { useAccount } from "@/api/queries";
import type { AccountSnapshot } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { STRIP, STRIP_GROUP, STRIP_NAME, STRIP_VALUE } from "@/components/stat-strip";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { FIGURES, useFigures, type FigureId } from "./figures";

/** The figures that a window of 1024 to 1439 px still shows. */
const SHORT: readonly FigureId[] = ["equity", "day", "loss"];
/** Each begins a group: what was made, what is at work, and the limit. */
const GROUP_STARTS: readonly FigureId[] = ["day", "cash", "loss"];

/**
 * The account in one row of 28 px, for the full width of the window. It has no buttons: stopping and
 * allowing trading are in `TradingState`.
 */
export function AccountFigures({ className }: { className?: string }) {
  const { data: account, error, isError, refetch } = useAccount();
  return (
    <section
      aria-label="Account figures"
      className={cn(
        "flex h-7 items-center gap-3 overflow-hidden whitespace-nowrap",
        STRIP,
        className,
      )}
    >
      {account ? (
        <>
          <Row account={account} />
          <PaperBadges synthetic={account.synthetic} className="ml-auto" />
        </>
      ) : isError ? (
        <NoAccount error={error} onRetry={() => void refetch()} />
      ) : (
        <p role="status" className="text-muted-foreground">
          Loading paper account
        </p>
      )}
    </section>
  );
}

export function NoAccount({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  if (isNoPrices(error)) {
    return (
      <p role="status" className="text-muted-foreground">
        The paper account needs daily prices first.
      </p>
    );
  }
  return (
    <div role="status" className="flex items-center gap-2">
      <span className="hidden text-destructive sm:inline">Paper account did not load</span>
      <span className="text-destructive sm:hidden">No account</span>
      <Button size="xs" variant="outline" onClick={onRetry}>
        Try again
      </Button>
    </div>
  );
}

/** The one place that marks the money, and the data when all of it is made up. */
export function PaperBadges({ synthetic, className }: { synthetic: boolean; className?: string }) {
  return (
    <span className={cn("flex shrink-0 gap-1", className)}>
      <SampleBadge label="Paper money" />
      {synthetic && <SampleBadge label="Sample" />}
    </span>
  );
}

function Row({ account }: { account: AccountSnapshot }) {
  const figures = useFigures(account);
  return (
    <dl className="flex min-w-0 items-center gap-x-3">
      {FIGURES.map((id) => {
        const figure = figures[id];
        if (!figure) return null;
        const { name, value, note, missing, short } = figure;
        return (
          <div
            key={id}
            title={note}
            className={cn(
              "items-baseline gap-1.5",
              SHORT.includes(id) ? "flex" : "hidden min-[1440px]:flex",
              id !== "equity" && SHORT.includes(id) && "max-lg:hidden",
              GROUP_STARTS.includes(id) && STRIP_GROUP,
            )}
          >
            <dt className={STRIP_NAME}>{name}</dt>
            <dd className={STRIP_VALUE}>
              {value}
              {short && (
                <span aria-hidden className="ml-1 text-2xs font-normal text-muted-foreground">
                  {short}
                </span>
              )}
              {missing && <span className="sr-only"> {note}</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

/** Every figure with its note, for a window too narrow for the row above. */
export function AccountSummary({ account }: { account: AccountSnapshot }) {
  const figures = useFigures(account);
  return (
    <dl
      aria-label="Account summary"
      className="grid shrink-0 grid-cols-2 gap-px border-b bg-border sm:grid-cols-4"
    >
      {FIGURES.map((id) => {
        const figure = figures[id];
        if (!figure) return null;
        const { name, value, note, missing } = figure;
        return (
          <div
            key={id}
            title={note}
            className={cn(
              "bg-card px-2.5 py-1.5",
              (id === "equity" || id === "whole") && "col-span-2",
            )}
          >
            <dt className="text-2xs text-muted-foreground">{name}</dt>
            <dd className={cn("font-semibold", id === "equity" && "text-xl")}>{value}</dd>
            {missing && <dd className="text-2xs text-muted-foreground">{note}</dd>}
          </div>
        );
      })}
    </dl>
  );
}
