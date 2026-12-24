import {
  ArrowLeftIcon,
  KeyRoundIcon,
  LockIcon,
  type LucideIcon,
  MonitorSmartphoneIcon,
  TableIcon,
  UsersIcon,
} from "lucide-react";
import { type ComponentType, useEffect, useRef } from "react";

import { useOwnAccount, useSession } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { EmptyState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { UsersSection } from "@/features/admin";
import { SignedInAs } from "@/features/session/signed-in-as";
import { backToWorkspace, navigate } from "@/lib/route";
import { cn } from "@/lib/utils";

import { RolesPage } from "./roles-page";
import { SecurityPage } from "./security-page";
import { SessionsPage } from "./sessions-page";

interface Place {
  path: string;
  title: string;
  lead: string;
  icon: LucideIcon;
  page: ComponentType;
  admin?: true;
}

const YOURS: Place[] = [
  {
    path: "/account",
    title: "Password and sign-in",
    lead: "How you prove that it’s you.",
    icon: KeyRoundIcon,
    page: SecurityPage,
  },
  {
    path: "/account/sessions",
    title: "Where you’re signed in",
    lead: "Every browser that is signed in as you now. End any that you don’t know.",
    icon: MonitorSmartphoneIcon,
    page: SessionsPage,
  },
];
const EVERYONES: Place[] = [
  {
    path: "/account/users",
    title: "Users",
    lead: "Who may sign in, and what they may do.",
    icon: UsersIcon,
    page: UsersPage,
    admin: true,
  },
  {
    path: "/account/roles",
    title: "What each role can do",
    lead: "The backend checks these on every call. The screens only follow them.",
    icon: TableIcon,
    page: RolesPage,
  },
];
const PLACES = [...YOURS, ...EVERYONES];

export const isAccountPath = (path: string): boolean =>
  path === "/account" || path.startsWith("/account/");

export function AccountScreen({ path }: { path: string }) {
  const place = PLACES.find((one) => one.path === path);
  const Page = place?.page;
  useOwnAccount();
  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center gap-2 border-b bg-card px-2 sm:px-3">
        <Button variant="ghost" size="sm" onClick={backToWorkspace}>
          <ArrowLeftIcon aria-hidden /> Workspace
        </Button>
        <span aria-hidden className="h-4 border-l" />
        <span className="font-semibold">Account</span>
        <div className="ml-auto">
          <SignedInAs />
        </div>
      </header>
      <div className="flex min-h-0 flex-1 flex-col md:flex-row">
        <nav
          aria-label="Account"
          className="flex shrink-0 gap-1 overflow-x-auto border-b bg-card p-2 md:w-60 md:flex-col md:gap-5 md:overflow-y-auto md:border-r md:border-b-0 md:p-3"
        >
          <NavGroup title="You" places={YOURS} path={path} />
          <NavGroup title="Workspace" places={EVERYONES} path={path} />
        </nav>
        {/* The page scrolls inside, so the way back stays in view. */}
        <main
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          aria-labelledby="account-title"
          className="min-h-0 min-w-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
        >
          <div className="grid max-w-4xl gap-6 p-4 sm:p-6 lg:p-8">
            <div className="grid gap-1">
              <Title key={path}>{place?.title ?? "There is no such page"}</Title>
              <p className="text-muted-foreground">{place?.lead ?? "Choose one from the menu."}</p>
            </div>
            {Page && <Page />}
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
    <h1 ref={title} id="account-title" tabIndex={-1} className="text-xl font-semibold outline-none">
      {children}
    </h1>
  );
}

/** On a phone the menu scrolls sideways, and the current page can be out of view. */
const showIt = (link: HTMLAnchorElement | null) =>
  link?.scrollIntoView({ block: "nearest", inline: "center" });

function NavGroup({ title, places, path }: { title: string; places: Place[]; path: string }) {
  const isAdmin = useSession().data?.role === "admin";
  return (
    <div className="flex gap-1 md:flex-col">
      <p className="hidden px-2 pb-1 text-xs text-muted-foreground md:block">{title}</p>
      {places.map(({ path: to, title, icon: Icon, admin }) => (
        <a
          key={to}
          ref={to === path ? showIt : undefined}
          href={to}
          aria-current={to === path ? "page" : undefined}
          onClick={(event) => {
            if (event.metaKey || event.ctrlKey || event.shiftKey) return;
            event.preventDefault();
            navigate(to);
          }}
          className={cn(
            "flex h-8 items-center gap-2 rounded-md px-2 whitespace-nowrap outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring",
            to === path && "bg-secondary font-medium text-secondary-foreground",
          )}
        >
          <Icon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
          {title}
          {admin && !isAdmin && (
            <>
              <LockIcon aria-hidden className="ml-auto size-3 shrink-0 text-muted-foreground" />
              <span className="sr-only">(for admins)</span>
            </>
          )}
        </a>
      ))}
    </div>
  );
}

function UsersPage() {
  const refusal = useRefusal("admin", "Managing users");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return (
    <div className="@container overflow-hidden rounded-lg border bg-card">
      <UsersSection title="Everyone with an account" heading="h2" />
    </div>
  );
}
