import type { LucideIcon } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

/** A centred column for a page. Wide content scrolls inside it and never pushes it sideways. */
export function PageBody({ className, ...props }: ComponentProps<"div">) {
  return (
    <div
      className={cn(
        "mx-auto grid w-full max-w-4xl grid-cols-1 content-start gap-6 p-4 sm:p-6 lg:p-8",
        className,
      )}
      {...props}
    />
  );
}

/** A page's title with its icon beside it, and what the page is for. */
export function PageHeader({
  icon: Icon,
  as: Heading = "h2",
  title,
  children,
  className,
  ...heading
}: Omit<ComponentProps<"h1">, "title"> & {
  icon?: LucideIcon | undefined;
  as?: "h1" | "h2";
  title: ReactNode;
}) {
  return (
    <div data-slot="page-header" className="flex items-start gap-3">
      {Icon && (
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-muted text-muted-foreground">
          <Icon aria-hidden className="size-4" />
        </span>
      )}
      <div className="grid min-w-0 gap-1">
        <Heading className={cn("text-xl font-semibold tracking-tight", className)} {...heading}>
          {title}
        </Heading>
        <div className="max-w-prose text-sm text-muted-foreground">{children}</div>
      </div>
    </div>
  );
}
