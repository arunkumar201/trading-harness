/** The pieces every public page is made of. */
import { ArrowRightIcon } from "lucide-react";
import { type ReactNode, useId } from "react";

import { useSession } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { signInOf, signInPath } from "@/lib/route";
import { cn } from "@/lib/utils";

import type { Status } from "./catalog";

export interface Action {
  label: string;
  to: string;
}

/** What this visitor can do next: it depends on the sign-in. */
export function useSiteCta(): { primary: Action; secondary: Action; signedIn: boolean } {
  const session = useSession().data;
  const signedIn = Boolean(session && (session.authenticated || !session.required));
  const signIn = session?.organisation?.slug ? signInOf(session.organisation.slug) : signInPath();
  const primary =
    session?.setup === "open"
      ? { label: "Create the first admin", to: "/setup" }
      : signedIn
        ? { label: "Open workspace", to: "/workspace" }
        : { label: "Sign in", to: signIn };
  const secondary = signedIn
    ? { label: "See the features", to: "/features" }
    : { label: "Get access", to: "/signup" };
  return { primary, secondary, signedIn };
}

/** The two buttons under a heading. */
export function Actions({ className }: { className?: string }) {
  const { primary, secondary } = useSiteCta();
  return (
    <div className={cn("flex flex-col gap-3 sm:flex-row sm:flex-wrap", className)}>
      <Button asChild size="lg" className="h-12 px-6 text-base">
        <PlaceLink to={primary.to} plain>
          {primary.label}
          <ArrowRightIcon aria-hidden />
        </PlaceLink>
      </Button>
      <Button asChild size="lg" variant="outline" className="h-12 px-6 text-base">
        <PlaceLink to={secondary.to} plain>
          {secondary.label}
        </PlaceLink>
      </Button>
    </div>
  );
}

export function StatusTag({ status }: { status: Status }) {
  return status === "now" ? (
    <Badge variant="up">Works today</Badge>
  ) : (
    <Badge variant="outline">Coming</Badge>
  );
}

/** The width and side margins of every page. */
export const WRAP = "mx-auto w-full max-w-7xl px-4 sm:px-6 lg:px-8";

export function Section({
  id,
  title,
  lead,
  children,
  className,
}: {
  id?: string;
  title: ReactNode;
  lead?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const heading = useId();
  return (
    <section id={id} aria-labelledby={heading} className={cn("py-16 lg:py-24", className)}>
      <div className={cn(WRAP, "grid gap-10")}>
        <div className="grid max-w-3xl gap-3">
          <h2
            id={heading}
            className="text-3xl font-semibold tracking-[-0.025em] text-balance sm:text-4xl"
          >
            {title}
          </h2>
          {lead && <p className="max-w-[62ch] text-lg text-muted-foreground">{lead}</p>}
        </div>
        {children}
      </div>
    </section>
  );
}

/** The top of every page but the landing page. */
export function PageHero({
  title,
  lead,
  children,
}: {
  title: ReactNode;
  lead: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="site-grid border-b border-border">
      <div className={cn(WRAP, "grid gap-5 py-14 lg:py-20")}>
        <h1 className="max-w-4xl text-4xl font-semibold tracking-[-0.035em] text-balance sm:text-5xl lg:text-6xl">
          {title}
        </h1>
        <p className="max-w-[62ch] text-lg text-muted-foreground">{lead}</p>
        {children}
      </div>
    </div>
  );
}

/** The frame around a picture of the product. It always says that the data is a sample. */
export function Window({
  title,
  children,
  className,
}: {
  title: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <figure
      aria-label={`${title}, preview with sample data`}
      className={cn(
        "min-w-0 overflow-hidden rounded-2xl border border-border bg-card shadow-2xl",
        className,
      )}
    >
      <div className="flex items-center gap-2 border-b border-border px-4 py-3">
        <span aria-hidden className="flex gap-1.5">
          <span className="size-2.5 rounded-full bg-muted-foreground/30" />
          <span className="size-2.5 rounded-full bg-muted-foreground/30" />
          <span className="size-2.5 rounded-full bg-primary" />
        </span>
        <span className="min-w-0 truncate text-sm text-muted-foreground">{title}</span>
        <Badge variant="sample" className="ml-auto">
          Sample data
        </Badge>
      </div>
      {children}
    </figure>
  );
}

/** The last call on a page. */
export function CtaBand({ title, lead }: { title: string; lead: string }) {
  return (
    <section className="site-grid border-t border-border">
      <div className={cn(WRAP, "flex flex-col gap-6 py-16 lg:flex-row lg:items-center")}>
        <div className="grid max-w-2xl gap-2 lg:mr-auto">
          <h2 className="text-2xl font-semibold tracking-[-0.025em] text-balance sm:text-3xl">
            {title}
          </h2>
          <p className="text-lg text-muted-foreground">{lead}</p>
        </div>
        <Actions />
      </div>
    </section>
  );
}
