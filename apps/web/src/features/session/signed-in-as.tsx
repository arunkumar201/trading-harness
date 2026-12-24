import {
  ActivityIcon,
  Building2Icon,
  ChevronDownIcon,
  CircleHelpIcon,
  DatabaseIcon,
  KeyRoundIcon,
  ListChecksIcon,
  LogOutIcon,
  MonitorSmartphoneIcon,
  TableIcon,
  UserRoundPlusIcon,
  UsersIcon,
} from "lucide-react";
import { toast } from "sonner";

import { errorMessage } from "@/api/client";
import { useSession } from "@/api/queries";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { navigate, setupAddress } from "@/lib/route";
import { cn } from "@/lib/utils";

import { useSignOut } from "./use-sign-out";

const HELP = [
  ["/start", "First steps", ListChecksIcon],
  ["/help", "Help", CircleHelpIcon],
  ["/status", "Status", ActivityIcon],
] as const;

/** Who is signed in, and the way to their account. The role decides which buttons work. */
export function SignedInAs({
  compact = false,
  className,
}: {
  /** On a phone it shows the letter alone, where the bar has no room for more. */
  compact?: boolean;
  className?: string;
}) {
  const session = useSession().data;
  const signOut = useSignOut();
  // The sample has a role, so that its buttons work, and nobody who could sign in.
  if (!session?.role || (!session.authenticated && !session.required)) return null;
  const { name, role, required, organisation } = session;
  // An installation with one organisation has no need to name it.
  const elsewhere = organisation && organisation.slug !== "default" ? organisation : null;
  const who = name ?? (required && role === "admin" ? "Owner" : null);
  const places = [
    ["/account", "Password and sign-in", KeyRoundIcon],
    ["/account/sessions", "Where you’re signed in", MonitorSmartphoneIcon],
    ["/account/data", "Your data", DatabaseIcon],
    ["/account/roles", "What each role can do", TableIcon],
    ...(role === "admin" ? [["/account/users", "Users", UsersIcon] as const] : []),
    ...(session.operator && required
      ? [["/account/organisations", "Organisations", Building2Icon] as const]
      : []),
  ] as const;
  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger
        title="Your account"
        className={cn(
          "h-8 min-w-0 rounded-md px-1.5 text-xs text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring",
          className,
        )}
      >
        <span className="flex min-w-0 items-center gap-1.5">
          <span
            aria-hidden
            className="grid size-6 shrink-0 place-items-center rounded-full bg-secondary font-medium text-secondary-foreground uppercase"
          >
            {(who ?? role).slice(0, 1)}
          </span>
          <span className={cn("truncate", compact && "max-sm:sr-only")}>
            <span className="sr-only">Signed in as </span>
            {who ? `${who}, ${role}` : role}
          </span>
          <ChevronDownIcon
            aria-hidden
            className={cn("size-3.5 shrink-0", compact && "max-sm:hidden")}
          />
        </span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel className="font-normal">
          <span className="block font-medium break-all">{who ?? "No sign-in is set up"}</span>
          <span className="block text-muted-foreground">
            {who
              ? `Signed in as ${role}${elsewhere ? ` in ${elsewhere.name}` : ""}`
              : "Anyone at this computer is an admin."}
          </span>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {session.setup === "open" && (
          <DropdownMenuItem onSelect={() => navigate(setupAddress())}>
            <UserRoundPlusIcon aria-hidden /> Make the first admin
          </DropdownMenuItem>
        )}
        {places.map(([to, title, Icon]) => (
          <DropdownMenuItem key={to} onSelect={() => navigate(to)}>
            <Icon aria-hidden /> {title}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        {HELP.map(([to, title, Icon]) => (
          <DropdownMenuItem key={to} onSelect={() => navigate(to)}>
            <Icon aria-hidden /> {title}
          </DropdownMenuItem>
        ))}
        {required && (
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
