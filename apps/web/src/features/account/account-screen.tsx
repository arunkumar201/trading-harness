import {
  BellIcon,
  BellRingIcon,
  BriefcaseBusinessIcon,
  Building2Icon,
  DatabaseIcon,
  DownloadIcon,
  GaugeIcon,
  KeyRoundIcon,
  LandmarkIcon,
  type LucideIcon,
  MonitorSmartphoneIcon,
  PlugIcon,
  TableIcon,
  UsersIcon,
} from "lucide-react";
import type { ComponentType } from "react";

import { useSession } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { EmptyState } from "@/components/panel-states";
import { SideScreen } from "@/components/side-screen";
import { Card } from "@/components/ui/card";
import { UsersSection } from "@/features/admin";
import { AlertTargetsPage } from "@/features/alert-targets";
import { AssistantsPage } from "@/features/assistants";
import { PlanPage } from "@/features/billing";
import { BrokersPage } from "@/features/brokers";
import { InvitationsSection } from "@/features/invitations";
import { OrganisationsPage } from "@/features/platform";
import { SignedInAs } from "@/features/session/signed-in-as";
import { backToWorkspace } from "@/lib/route";

import { AlertsPage } from "./alerts-page";
import { CompanyPage } from "./company-page";
import { ExportPage, OwnDataPage } from "./data-pages";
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
  operator?: true;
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
  {
    path: "/account/your-alerts",
    title: "Your alerts",
    lead: "Which alerts reach you, how, and when it should be quiet. This is for you alone.",
    icon: BellRingIcon,
    page: AlertsPage,
  },
  {
    path: "/account/brokers",
    title: "Brokers",
    lead: "Connect your broker to see what you hold there. The app only reads: it places no orders.",
    icon: LandmarkIcon,
    page: BrokersPage,
  },
  {
    path: "/account/assistants",
    title: "Assistants",
    lead: "Let an AI assistant that you already use look things up here.",
    icon: PlugIcon,
    page: AssistantsPage,
  },
  {
    path: "/account/data",
    title: "Your data",
    lead: "Take a copy of what the app holds about you, or close your account.",
    icon: DatabaseIcon,
    page: OwnDataPage,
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
    path: "/account/company",
    title: "Company sign-in",
    lead: "Let people sign in with the account that they have at your company.",
    icon: BriefcaseBusinessIcon,
    page: CompanyPage,
    admin: true,
  },
  {
    path: "/account/roles",
    title: "What each role can do",
    lead: "The server checks these every time, whatever a screen shows.",
    icon: TableIcon,
    page: RolesPage,
  },
  {
    path: "/account/export",
    title: "Data export",
    lead: "Take a copy of what this workspace shares.",
    icon: DownloadIcon,
    page: ExportPage,
    admin: true,
  },
  {
    path: "/account/plan",
    title: "Plan and usage",
    lead: "What your plan has room for, and how much of it is in use.",
    icon: GaugeIcon,
    page: PlanPage,
    admin: true,
  },
  {
    path: "/account/alerts",
    title: "Where alerts go",
    lead: "The inbox in the app always gets them. They can also go to a mailbox, a webhook or Telegram.",
    icon: BellIcon,
    page: AlertTargetsPage,
    admin: true,
  },
];
const PLATFORM: Place[] = [
  {
    path: "/account/organisations",
    title: "Organisations",
    lead: "The customers on this server. What is inside them stays theirs.",
    icon: Building2Icon,
    page: OrganisationsPage,
    operator: true,
  },
];
const PLACES = [...YOURS, ...EVERYONES, ...PLATFORM];

/** Maps `/settings` and `/settings/*` aliases onto canonical `/account` paths. */
export function normalizeSettingsPath(path: string): string {
  if (path === "/settings" || path === "/settings/") return "/account";
  if (path.startsWith("/settings/")) return `/account${path.slice("/settings".length)}`;
  return path;
}

export const isAccountPath = (path: string): boolean => {
  const normalized = normalizeSettingsPath(path);
  return normalized === "/account" || normalized.startsWith("/account/");
};

export function AccountScreen({ path }: { path: string }) {
  const session = useSession().data;
  const isAdmin = session?.role === "admin";
  const normalizedPath = normalizeSettingsPath(path);
  const place = PLACES.find((one) => one.path === normalizedPath);
  const Page = place?.page;
  const menu = (places: Place[]) =>
    places.map((one) => ({ ...one, locked: Boolean(one.admin) && !isAdmin }));
  return (
    <SideScreen
      name="Account"
      back={{ title: "Workspace", go: backToWorkspace }}
      aside={<SignedInAs />}
      groups={[
        { title: "You", places: menu(YOURS) },
        { title: "Workspace", places: menu(EVERYONES) },
        ...(session?.operator ? [{ title: "Server", places: menu(PLATFORM) }] : []),
      ]}
      path={normalizedPath}
      title={place?.title ?? "There is no such page"}
      lead={place?.lead ?? "Choose one from the menu."}
    >
      {Page && <Page />}
    </SideScreen>
  );
}

function UsersPage() {
  const refusal = useRefusal("admin", "Managing users");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return (
    <div className="grid gap-5">
      <Card className="@container gap-0 overflow-hidden py-0">
        <UsersSection title="Everyone with an account" heading="h2" />
      </Card>
      <InvitationsSection />
    </div>
  );
}
