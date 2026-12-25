import {
  AlertTriangleIcon,
  CircleAlertIcon,
  FlaskConicalIcon,
  InfoIcon,
  XIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

const ROWS = Array.from({ length: 12 }, (_, i) => i);
const LIST_WIDTHS = ["w-full", "w-11/12", "w-5/6", "w-full", "w-4/5", "w-11/12"];

export type LoadingVariant = "list" | "table" | "cards" | "chart";

export function LoadingState({
  label,
  rows = 6,
  variant = "list",
  className,
}: {
  label: string;
  rows?: number;
  variant?: LoadingVariant;
  className?: string;
}) {
  const count = Math.min(rows, ROWS.length);
  return (
    <div role="status" className={cn("flex flex-col gap-2.5 p-3", className)}>
      <span className="sr-only">{label}</span>
      {variant === "chart" ? (
        <>
          <div className="flex items-center justify-between gap-2">
            <Skeleton className="h-5 w-32" />
            <div className="flex gap-1.5">
              <Skeleton className="h-5 w-10" />
              <Skeleton className="h-5 w-10" />
              <Skeleton className="h-5 w-10" />
            </div>
          </div>
          <Skeleton className="h-44 w-full rounded-lg" />
          <div className="flex justify-between gap-2">
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-12" />
            <Skeleton className="h-3 w-12" />
          </div>
        </>
      ) : variant === "cards" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {ROWS.slice(0, Math.min(count, 4)).map((index) => (
            <div
              key={index}
              className="flex flex-col gap-2 rounded-lg border border-border bg-card p-3"
            >
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-3 w-4/5" />
            </div>
          ))}
        </div>
      ) : variant === "table" ? (
        <div className="flex flex-col gap-1.5">
          <div className="grid grid-cols-4 gap-2 border-b border-border pb-2">
            <Skeleton className="h-3.5 w-3/4" />
            <Skeleton className="h-3.5 w-1/2" />
            <Skeleton className="h-3.5 w-2/3" />
            <Skeleton className="ml-auto h-3.5 w-1/2" />
          </div>
          {ROWS.slice(0, count).map((index) => (
            <div key={index} className="grid grid-cols-4 gap-2 py-1">
              <Skeleton className="h-4 w-4/5" />
              <Skeleton className="h-4 w-2/3" />
              <Skeleton className="h-4 w-3/4" />
              <Skeleton className="ml-auto h-4 w-1/2" />
            </div>
          ))}
        </div>
      ) : (
        ROWS.slice(0, count).map((index) => (
          <Skeleton key={index} className={cn("h-5", LIST_WIDTHS[index % LIST_WIDTHS.length])} />
        ))
      )}
    </div>
  );
}

/** Says what is missing and what to do about it. */
export function EmptyState({
  title,
  children,
  action,
  icon,
  className,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  icon?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn("flex h-full flex-col items-start justify-center gap-2 px-4 py-6", className)}
    >
      {icon && (
        <div
          aria-hidden
          className="flex size-8 items-center justify-center rounded-md border border-border bg-muted text-muted-foreground [&_svg]:size-4"
        >
          {icon}
        </div>
      )}
      <div className="space-y-1">
        <p className="font-medium text-foreground">{title}</p>
        {children && <div className="max-w-prose text-xs text-muted-foreground">{children}</div>}
      </div>
      {action && <div className="mt-1">{action}</div>}
    </div>
  );
}

export function ErrorState({
  error,
  onRetry,
  title,
  className,
}: {
  error: unknown;
  onRetry?: () => void;
  title?: string;
  className?: string;
}) {
  // Nothing failed: a new install has no prices until someone loads them.
  if (error instanceof ApiError && error.code === "no_prices_loaded") {
    return (
      <EmptyState title="No daily prices loaded yet" className={className}>
        Load past days in the Data panel.
      </EmptyState>
    );
  }
  return (
    <div
      role="alert"
      className={cn("flex h-full flex-col items-start justify-center gap-2.5 px-4 py-6", className)}
    >
      <div className="flex items-start gap-2.5 rounded-lg border border-destructive/30 bg-destructive-fill px-3 py-2.5 text-destructive">
        <CircleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
        <div className="space-y-0.5 text-xs">
          {title && <p className="font-semibold">{title}</p>}
          <p>{errorMessage(error)}</p>
        </div>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export type InlineBannerVariant = "info" | "warning" | "destructive" | "sample";

const BANNER_STYLE: Record<InlineBannerVariant, string> = {
  info: "border-info/30 bg-info-fill text-info",
  warning: "border-warning/30 bg-warning-fill text-warning",
  destructive: "border-destructive/30 bg-destructive-fill text-destructive",
  sample: "border-sample/30 bg-sample-fill text-sample",
};

const BANNER_ICON = {
  info: InfoIcon,
  warning: AlertTriangleIcon,
  destructive: CircleAlertIcon,
  sample: FlaskConicalIcon,
} as const;

export function InlineBanner({
  variant = "info",
  title,
  children,
  action,
  onDismiss,
  className,
}: {
  variant?: InlineBannerVariant;
  title?: string;
  children?: ReactNode;
  action?: ReactNode;
  onDismiss?: () => void;
  className?: string;
}) {
  const Icon = BANNER_ICON[variant];
  return (
    <div
      role={variant === "destructive" ? "alert" : "status"}
      className={cn(
        "flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs",
        BANNER_STYLE[variant],
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2">
        <Icon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
        <div className="min-w-0 space-y-0.5">
          {title && <p className="font-semibold">{title}</p>}
          {children && <div className="opacity-95">{children}</div>}
        </div>
      </div>
      {(action || onDismiss) && (
        <div className="flex shrink-0 items-center gap-1.5">
          {action}
          {onDismiss && (
            <button
              type="button"
              onClick={onDismiss}
              aria-label="Dismiss"
              className="rounded-sm p-1 opacity-75 transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring"
            >
              <XIcon aria-hidden className="size-3.5" />
            </button>
          )}
        </div>
      )}
    </div>
  );
}
