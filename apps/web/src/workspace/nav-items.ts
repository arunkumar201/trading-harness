import {
  ActivityIcon,
  ArrowLeftRightIcon,
  BellIcon,
  BellRingIcon,
  BookmarkIcon,
  BrainCircuitIcon,
  BriefcaseBusinessIcon,
  BriefcaseIcon,
  Building2Icon,
  CandlestickChartIcon,
  CircleHelpIcon,
  ClipboardListIcon,
  CompassIcon,
  DatabaseIcon,
  DownloadIcon,
  FlaskConicalIcon,
  GaugeIcon,
  GlobeIcon,
  HardDriveIcon,
  KeyRoundIcon,
  LandmarkIcon,
  LayoutDashboardIcon,
  LayoutGridIcon,
  LifeBuoyIcon,
  LightbulbIcon,
  ListChecksIcon,
  type LucideIcon,
  MicroscopeIcon,
  MonitorSmartphoneIcon,
  NewspaperIcon,
  PlugIcon,
  ScrollTextIcon,
  SettingsIcon,
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  TableIcon,
  TargetIcon,
  TrendingUpIcon,
  UsersIcon,
} from "lucide-react";

import { useSession } from "@/api/queries";

import { useIsAllowed } from "./allowed";
import type { AnyPanel } from "./preferences";

/** A view of the workspace, a panel of the desk, or a page with an address of its own. */
export type Place = { view: "desk" | "assistant" | "goals" } | { panel: AnyPanel } | { to: string };

export interface NavItem {
  id: string;
  label: string;
  icon: LucideIcon;
  place: Place;
  /** Admins only. A panel is left out for others, a page shows a lock. */
  adminOnly?: boolean;
  /** Only for whoever runs the server. */
  operatorOnly?: boolean;
}

export type NavGroupId = "workspace" | "markets" | "intelligence" | "settings" | "support";

export interface NavGroup {
  id: NavGroupId;
  title: string;
  icon: LucideIcon;
  /** Starts closed, until the person opens it. */
  closed?: boolean;
  items: readonly NavItem[];
}

const view = (id: "desk" | "assistant" | "goals", label: string, icon: LucideIcon): NavItem => ({
  id,
  label,
  icon,
  place: { view: id },
});

const panel = (id: AnyPanel, label: string, icon: LucideIcon, adminOnly = false): NavItem => ({
  id,
  label,
  icon,
  place: { panel: id },
  adminOnly,
});

const page = (
  to: string,
  label: string,
  icon: LucideIcon,
  only: Pick<NavItem, "adminOnly" | "operatorOnly"> = {},
): NavItem => ({ id: to, label, icon, place: { to }, ...only });

/** Every destination, shared by the sidebar, the search box and Customize. */
export const NAV_GROUPS: readonly NavGroup[] = [
  {
    id: "workspace",
    title: "Overview",
    icon: LayoutDashboardIcon,
    items: [
      view("desk", "Trading Desk", LayoutGridIcon),
      view("assistant", "Assistant", SparklesIcon),
      view("goals", "Goals", TargetIcon),
    ],
  },
  {
    id: "markets",
    title: "Markets & Trading",
    icon: CandlestickChartIcon,
    items: [
      panel("watchlist", "Watchlist", BookmarkIcon),
      panel("screener", "Screener", SlidersHorizontalIcon),
      panel("leads", "Daily Leads", LightbulbIcon),
      panel("movers", "Movers", TrendingUpIcon),
      panel("chart", "Chart", CandlestickChartIcon),
      panel("trade", "Trade Ticket", ArrowLeftRightIcon),
      panel("positions", "Positions & Performance", BriefcaseIcon),
      panel("orders", "Orders", ClipboardListIcon),
      panel("alerts", "Alerts", BellRingIcon),
    ],
  },
  {
    id: "intelligence",
    title: "Intelligence & Ops",
    icon: MicroscopeIcon,
    items: [
      panel("news", "News", NewspaperIcon),
      panel("research", "Research", MicroscopeIcon),
      panel("backtests", "Backtests", FlaskConicalIcon),
      panel("predictions", "AI View", BrainCircuitIcon),
      panel("audit", "Activity Log", ScrollTextIcon),
      panel("data", "Data Status", DatabaseIcon),
      panel("admin", "Admin & Risk Limits", ShieldAlertIcon, true),
    ],
  },
  {
    id: "settings",
    title: "Settings",
    icon: SettingsIcon,
    closed: true,
    items: [
      page("/account/brokers", "Brokers", LandmarkIcon),
      page("/account", "Password and sign-in", KeyRoundIcon),
      page("/account/sessions", "Where you’re signed in", MonitorSmartphoneIcon),
      page("/account/assistants", "Assistants", PlugIcon),
      page("/account/users", "Users", UsersIcon, { adminOnly: true }),
      page("/account/roles", "What each role can do", TableIcon),
      page("/account/market", "Country and market", GlobeIcon),
      page("/account/company", "Company sign-in", BriefcaseBusinessIcon, { adminOnly: true }),
      page("/account/plan", "Plan and usage", GaugeIcon, { adminOnly: true }),
      page("/account/alerts", "Where alerts go", BellIcon, { adminOnly: true }),
      page("/account/data", "Your data", HardDriveIcon),
      page("/account/export", "Data export", DownloadIcon, { adminOnly: true }),
      page("/account/organisations", "Organisations", Building2Icon, { operatorOnly: true }),
    ],
  },
  {
    id: "support",
    title: "Onboarding & Support",
    icon: LifeBuoyIcon,
    closed: true,
    items: [
      page("/start", "First steps", ListChecksIcon),
      page("/help", "Help", CircleHelpIcon),
      page("/status", "Status", ActivityIcon),
      page("/welcome", "Landing Preview", CompassIcon),
    ],
  },
];

/** The groups with what this person may see. */
export function useNavGroups(): readonly NavGroup[] {
  const session = useSession().data;
  const isAllowed = useIsAllowed();
  const isOperator = Boolean(session?.operator && session.required);
  return NAV_GROUPS.map((group) => ({
    ...group,
    items: group.items.filter(
      (item) =>
        (!item.operatorOnly || isOperator) &&
        (!("panel" in item.place) || isAllowed(item.place.panel)),
    ),
  }));
}
