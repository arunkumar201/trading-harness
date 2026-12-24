import { ArrowLeftIcon, LockIcon, type LucideIcon } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { PlaceLink } from "./place-link";

export interface SidePlace {
  path: string;
  title: string;
  icon: LucideIcon;
  /** For admins only, and this person is none. */
  locked?: boolean;
}

/** A screen of its own beside the workspace: the way back on top, a menu at the side, one page. */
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
          {groups.map(({ title, places }) => (
            <div key={title} className="contents gap-1 md:flex md:flex-col">
              <p className="hidden px-2 pb-1 text-xs text-muted-foreground md:block">{title}</p>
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

/** As with a new page, a screen reader starts at the top of what changed. */
function Title({ children }: { children: string }) {
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => title.current?.focus(), []);
  return (
    <h1 ref={title} id="side-title" tabIndex={-1} className="text-xl font-semibold outline-none">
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
