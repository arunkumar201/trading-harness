import { ArrowLeftIcon, type LucideIcon } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";

import { useSession } from "@/api/queries";
import { PageBody, PageHeader } from "@/components/page";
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
  icon,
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
  /** The page's icon, when it is not one of `groups`. */
  icon?: LucideIcon | undefined;
  children?: ReactNode;
}) {
  const session = useSession().data;
  const isStandalone =
    Boolean(session?.required && !session.authenticated) || back.title === "Sign in";
  const places = groups.flatMap((group) => group.places);
  const pageIcon =
    icon ??
    (
      places.find((place) => place.path === path) ??
      places.find((place) => path.startsWith(`${place.path}/`))
    )?.icon;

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
            <PageBody>
              <Title key={path} icon={pageIcon} title={title}>
                {lead}
              </Title>
              {children}
            </PageBody>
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
      <PageBody>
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

          <Title key={path} icon={pageIcon} title={title}>
            {lead}
          </Title>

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

        <div className="grid grid-cols-1 gap-6">{children}</div>
      </PageBody>
    </AppShell>
  );
}

/** As with a new page, a screen reader starts at the top of what changed. */
function Title({
  icon,
  title,
  children,
}: {
  icon: LucideIcon | undefined;
  title: string;
  children: ReactNode;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => heading.current?.focus(), []);
  return (
    <PageHeader
      as="h1"
      icon={icon}
      title={title}
      ref={heading}
      id="side-title"
      tabIndex={-1}
      className="outline-none"
    >
      {children}
    </PageHeader>
  );
}

function NavLink({
  place: { path, title, icon: Icon },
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
    </PlaceLink>
  );
}

function PillLink({
  place: { path, title, icon: Icon },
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
    </PlaceLink>
  );
}
