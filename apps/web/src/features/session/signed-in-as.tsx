import {
  ActivityIcon,
  BellIcon,
  Building2Icon,
  ChevronDownIcon,
  CircleHelpIcon,
  DatabaseIcon,
  DownloadIcon,
  GaugeIcon,
  KeyRoundIcon,
  LandmarkIcon,
  ListChecksIcon,
  LogInIcon,
  LogOutIcon,
  MonitorSmartphoneIcon,
  PlugIcon,
  TableIcon,
  UserRoundPlusIcon,
  UsersIcon,
} from "lucide-react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useApi } from "@/api/context";
import { useSession } from "@/api/queries";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { navigate, setupAddress, signInAddress } from "@/lib/route";
import { cn } from "@/lib/utils";

import { useSignOut } from "./use-sign-out";

const HELP = [
  ["/start", "First steps", ListChecksIcon],
  ["/help", "Help", CircleHelpIcon],
  ["/status", "Status", ActivityIcon],
] as const;

/** Who is signed in (or local/sample mode), and the way to account settings and brokers. */
export function SignedInAs({
  compact = false,
  className,
}: {
  /**
   * The avatar alone, for a bar. Who it is stays for a screen reader and heads the menu. "Sign in"
   * is still written out from 640px up, and "Sample mode" from 768px up.
   */
  compact?: boolean;
  className?: string;
}) {
  const sample = useApi().kind === "sample";
  const session = useSession().data;
  const signOut = useSignOut();

  const required = Boolean(session?.required);
  const authenticated = Boolean(session?.authenticated);
  const role = session?.role ?? null;
  const name = session?.name ?? null;
  const organisation = session?.organisation ?? null;
  const elsewhere = organisation && organisation.slug !== "default" ? organisation : null;

  const isAuthSession = authenticated && role !== null;
  const isUnauthenticatedLocked = required && !authenticated;
  const isAdmin = role === "admin" || (!required && !isUnauthenticatedLocked);

  const who = isAuthSession ? (name ?? (required && role === "admin" ? "Owner" : null)) : null;

  const triggerText = isAuthSession
    ? who
      ? `${who}, ${role}`
      : role
    : sample
      ? "Sample mode"
      : isUnauthenticatedLocked
        ? "Sign in"
        : "Local admin";

  // Sample mode marks made-up data, and "Sign in" is a thing to do: neither hides behind a glyph.
  const worded = !isAuthSession && (sample || isUnauthenticatedLocked);

  const avatarGlyph = isAuthSession
    ? (who ?? role).slice(0, 1)
    : sample
      ? "S"
      : isUnauthenticatedLocked
        ? "?"
        : "L";

  const headerTitle = isAuthSession
    ? (who ?? "Owner")
    : sample
      ? "Sample mode"
      : isUnauthenticatedLocked
        ? "Not signed in"
        : "Local admin";

  const headerSubtitle = isAuthSession
    ? `Signed in as ${role}${elsewhere ? ` in ${elsewhere.name}` : ""}`
    : sample
      ? "Simulated market and paper account."
      : isUnauthenticatedLocked
        ? "Sign in to access your workspace."
        : "No sign-in is set up. Anyone at this computer is an admin.";

  const personalPlaces = [
    ["/account/brokers", "Brokers", LandmarkIcon],
    ["/account", "Settings & Account", KeyRoundIcon],
    ["/account/sessions", "Where you’re signed in", MonitorSmartphoneIcon],
    ["/account/assistants", "Assistants / MCP", PlugIcon],
    ["/account/data", "Your data", DatabaseIcon],
  ] as const;

  const workspacePlaces = [
    ["/account/roles", "What each role can do", TableIcon],
    ...(isAdmin
      ? ([
          ["/account/users", "Users", UsersIcon],
          ["/account/plan", "Plan and usage", GaugeIcon],
          ["/account/alerts", "Where alerts go", BellIcon],
          ["/account/export", "Data export", DownloadIcon],
        ] as const)
      : []),
    ...(session?.operator && required
      ? ([["/account/organisations", "Organisations", Building2Icon]] as const)
      : []),
  ] as const;

  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger
        title="Your account"
        className={cn(
          "flex h-8 min-w-0 items-center rounded-md px-1.5 text-xs text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring",
          className,
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <Avatar size="sm" aria-hidden className="size-6 shrink-0">
            <AvatarFallback
              className={cn(
                "text-2xs font-semibold uppercase",
                sample && "bg-sample-fill text-sample",
              )}
            >
              {avatarGlyph}
            </AvatarFallback>
          </Avatar>
          <span
            className={cn(
              "truncate",
              // A tablet's bar has no room for "Sample mode": the sample mark is under the bar there.
              compact && (worded ? (sample ? "max-md:sr-only" : "max-sm:sr-only") : "sr-only"),
            )}
          >
            {isAuthSession && <span className="sr-only">Signed in as </span>}
            {triggerText}
          </span>
          <ChevronDownIcon aria-hidden className={cn("size-3.5 shrink-0", compact && "hidden")} />
        </span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel className="font-normal">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium break-all text-foreground">{headerTitle}</span>
            {sample && (
              <Badge variant="sample" className="h-4 px-1.5 text-2xs">
                Sample
              </Badge>
            )}
            {!sample && !required && (
              <Badge variant="secondary" className="h-4 px-1.5 text-2xs">
                Local
              </Badge>
            )}
          </div>
          <span className="mt-0.5 block text-xs text-muted-foreground">{headerSubtitle}</span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {session?.setup === "open" && (
          <DropdownMenuItem onSelect={() => navigate(setupAddress())}>
            <UserRoundPlusIcon aria-hidden /> Make the first admin
          </DropdownMenuItem>
        )}
        {isUnauthenticatedLocked && (
          <DropdownMenuItem onSelect={() => navigate(signInAddress())}>
            <LogInIcon aria-hidden /> Sign in
          </DropdownMenuItem>
        )}
        {!isUnauthenticatedLocked && (
          <>
            {personalPlaces.map(([to, title, Icon]) => (
              <DropdownMenuItem key={to} onSelect={() => navigate(to)}>
                <Icon aria-hidden /> {title}
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            {workspacePlaces.map(([to, title, Icon]) => (
              <DropdownMenuItem key={to} onSelect={() => navigate(to)}>
                <Icon aria-hidden /> {title}
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
          </>
        )}
        {HELP.map(([to, title, Icon]) => (
          <DropdownMenuItem key={to} onSelect={() => navigate(to)}>
            <Icon aria-hidden /> {title}
          </DropdownMenuItem>
        ))}
        {required && authenticated && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem
              onSelect={() => {
                signOut().catch((error: unknown) => toast.error(errorMessage(error)));
              }}
            >
              <LogOutIcon aria-hidden /> Sign out
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
