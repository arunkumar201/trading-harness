import { ArrowLeftIcon, LockIcon, type LucideIcon } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";

import { useSession } from "@/api/queries";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { AppShell } from "@/workspace/app-shell";

import { PlaceLink } from "./place-link";

export interface SidePlace {
  path: string;
  title: string;
  icon: LucideIcon;
  /** For admins only, and this person is none. */
  locked?: boolean;
}

/**
 * A screen beside the workspace: integrates with AppShell (breadcrumb + contextual sub-nav) when
 * in an authenticated or local session, and stays standalone for signed-out legal notices.
 */
export function SideScreen({
  name,
  back,
  aside,
  groups,
  path,
  title,
  lead,
  children,
}: {
  /** What the group of pages is called. */
  name: string;
  back: { title: string; go: () => void };
  aside?: ReactNode;
  groups: readonly { title: string; places: readonly SidePlace[] }[];
  path: string;
  title: string;
  lead: ReactNode;
  children?: ReactNode;
}) {
  const session = useSession().data;
  const isStandalone =
    Boolean(session?.required && !session.authenticated) || back.title === "Sign in";

  if (isStandalone) {
    return (
      <div className="flex h-dvh flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-card px-2 sm:px-3">
          <Button variant="ghost" size="sm" onClick={back.go}>
            <ArrowLeftIcon aria-hidden /> {back.title}
          </Button>
          <span aria-hidden className="h-4 border-l" />
          <span className="font-semibold">{name}</span>
          <div className="ml-auto">{aside}</div>
        </header>
        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          <nav
            aria-label={name}
            className="grid shrink-0 grid-cols-2 gap-1 border-b bg-card p-2 md:flex md:w-60 md:flex-col md:gap-5 md:overflow-y-auto md:border-r md:border-b-0 md:p-3"
          >
            {groups.map(({ title: groupTitle, places }) => (
              <div key={groupTitle} className="contents gap-1 md:flex md:flex-col">
                <p className="hidden px-2 pb-1 text-xs text-muted-foreground md:block">
                  {groupTitle}
                </p>
                {places.map((place) => (
                  <NavLink
                    key={place.path}
                    place={place}
                    isHere={path === place.path}
                    isInside={path.startsWith(`${place.path}/`)}
                  />
                ))}
              </div>
            ))}
          </nav>
          {/* The page scrolls inside, so the way back stays in view. */}
          <main
            // Another page starts at its top.
            key={path}
            // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
            tabIndex={0}
            aria-labelledby="side-title"
            className="min-h-0 min-w-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
          >
            <div className="grid max-w-4xl gap-6 p-4 sm:p-6 lg:p-8">
              <div className="grid gap-1">
                <Title key={path}>{title}</Title>
                <div className="max-w-prose text-muted-foreground">{lead}</div>
              </div>
              {children}
            </div>
          </main>
        </div>
      </div>
    );
  }

  return (
    <AppShell
      inWorkspace={false}
      brandAs="span"
      mainKey={path}
      mainTabIndex={0}
      mainLabelledBy="side-title"
      mainClassName="min-w-0 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <div className="mx-auto grid w-full max-w-5xl gap-6 p-4 sm:p-6 lg:p-8">
        <div className="grid gap-3 border-b pb-5">
          <Breadcrumb>
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink asChild>
                  <button
                    type="button"
                    onClick={back.go}
                    className="inline-flex items-center gap-1 rounded-xs outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <ArrowLeftIcon aria-hidden className="size-3" />
                    {back.title}
                  </button>
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <span className="text-muted-foreground">{name}</span>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>{title}</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>

          <div className="grid gap-1">
            <Title key={path}>{title}</Title>
            <div className="max-w-prose text-sm text-muted-foreground">{lead}</div>
          </div>

          {groups.length > 0 && (
            <nav aria-label={name} className="flex flex-wrap items-center gap-1.5 pt-1">
              {groups.map(({ title: groupTitle, places }) => (
                <div key={groupTitle} className="contents">
                  {places.map((place) => (
                    <PillLink
                      key={place.path}
                      place={place}
                      isHere={path === place.path}
                      isInside={path.startsWith(`${place.path}/`)}
                    />
                  ))}
                </div>
              ))}
            </nav>
          )}
        </div>

        <div className="grid max-w-4xl gap-6">{children}</div>
      </div>
    </AppShell>
  );
}

/** As with a new page, a screen reader starts at the top of what changed. */
function Title({ children }: { children: string }) {
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  return (
    <h1
      ref={title}
      id="side-title"
      tabIndex={-1}
      className="text-xl font-semibold tracking-tight outline-none"
    >
      {children}
    </h1>
  );
}

function NavLink({
  place: { path, title, icon: Icon, locked = false },
  isHere,
  isInside,
}: {
  place: SidePlace;
  isHere: boolean;
  /** A page under this one is open. `/account` has its pages in the menu, so there it says nothing. */
  isInside: boolean;
}) {
  const isMarked = isHere || (isInside && path !== "/account");
  return (
    <PlaceLink
      plain
      to={path}
      aria-current={isHere ? "page" : undefined}
      className={cn(
        "flex h-9 min-w-0 items-center gap-2 rounded-md px-2 whitespace-nowrap hover:bg-accent md:h-8",
        isMarked && "bg-secondary font-medium text-secondary-foreground",
      )}
    >
      <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <span className="truncate">{title}</span>
      {locked && (
        <>
          <LockIcon aria-hidden className="ml-auto size-3 shrink-0 text-muted-foreground" />
          <span className="sr-only">(for admins)</span>
        </>
      )}
    </PlaceLink>
  );
}

function PillLink({
  place: { path, title, icon: Icon, locked = false },
  isHere,
  isInside,
}: {
  place: SidePlace;
  isHere: boolean;
  isInside: boolean;
}) {
  const isMarked = isHere || (isInside && path !== "/account");
  return (
    <PlaceLink
      plain
      to={path}
      aria-current={isHere ? "page" : undefined}
      className={cn(
        "inline-flex h-7 items-center gap-1.5 rounded-md border px-2.5 text-xs whitespace-nowrap transition-colors hover:bg-accent",
        isMarked
          ? "border-border bg-secondary font-medium text-secondary-foreground"
          : "border-transparent bg-muted/50 text-muted-foreground hover:text-foreground",
      )}
    >
      <Icon aria-hidden className="size-3.5 shrink-0" />
      <span>{title}</span>
      {locked && (
        <>
          <LockIcon aria-hidden className="size-3 shrink-0 opacity-70" />
          <span className="sr-only">(for admins)</span>
        </>
      )}
    </PlaceLink>
  );
}
