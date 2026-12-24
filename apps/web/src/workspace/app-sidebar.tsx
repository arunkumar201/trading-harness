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
  HardDriveIcon,
  KeyRoundIcon,
  LandmarkIcon,
  LayoutGridIcon,
  ListChecksIcon,
  LockIcon,
  type LucideIcon,
  MicroscopeIcon,
  MonitorSmartphoneIcon,
  NewspaperIcon,
  PlugIcon,
  ScrollTextIcon,
  ShieldAlertIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  TableIcon,
  TargetIcon,
  TrendingUpIcon,
  UsersIcon,
} from "lucide-react";
import { useQueryState } from "nuqs";
import type { MouseEvent } from "react";

import { useSession } from "@/api/queries";
import { useIsAdmin } from "@/api/roles";
import { useUnreadAlerts } from "@/api/tool-queries";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarSeparator,
  useSidebar,
} from "@/components/ui/sidebar";
import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { navigate, usePath } from "@/lib/route";

import { focusPanel } from "./focus-panel";
import { placeOf, useIntents, usePreferences, type AnyPanel } from "./preferences";

const isWorkspacePath = (path: string) =>
  path === "/" || path === "/workspace" || path.startsWith("/workspace/");

interface PanelItem {
  panel: AnyPanel;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
}

interface RouteItem {
  to: string;
  label: string;
  icon: LucideIcon;
  adminOnly?: boolean;
  operatorOnly?: boolean;
}

const MARKETS_AND_TRADING: readonly PanelItem[] = [
  { panel: "watchlist", label: "Watchlist", icon: BookmarkIcon },
  { panel: "screener", label: "Screener", icon: SlidersHorizontalIcon },
  { panel: "movers", label: "Movers", icon: TrendingUpIcon },
  { panel: "chart", label: "Chart", icon: CandlestickChartIcon },
  { panel: "trade", label: "Trade Ticket", icon: ArrowLeftRightIcon },
  { panel: "positions", label: "Positions & Performance", icon: BriefcaseIcon },
  { panel: "orders", label: "Orders", icon: ClipboardListIcon },
  { panel: "alerts", label: "Alerts", icon: BellRingIcon },
];

const INTELLIGENCE_AND_OPS: readonly PanelItem[] = [
  { panel: "news", label: "News", icon: NewspaperIcon },
  { panel: "research", label: "Research", icon: MicroscopeIcon },
  { panel: "backtests", label: "Backtests", icon: FlaskConicalIcon },
  { panel: "predictions", label: "AI View", icon: BrainCircuitIcon },
  { panel: "audit", label: "Activity Log", icon: ScrollTextIcon },
  { panel: "data", label: "Data Status", icon: DatabaseIcon },
  { panel: "admin", label: "Admin & Risk Limits", icon: ShieldAlertIcon, adminOnly: true },
];

const SETTINGS_ITEMS: readonly RouteItem[] = [
  { to: "/account/brokers", label: "Brokers", icon: LandmarkIcon },
  { to: "/account", label: "Account & Security", icon: KeyRoundIcon },
  { to: "/account/sessions", label: "Sessions", icon: MonitorSmartphoneIcon },
  { to: "/account/assistants", label: "Assistants / MCP", icon: PlugIcon },
  { to: "/account/users", label: "Users", icon: UsersIcon, adminOnly: true },
  { to: "/account/roles", label: "Roles & Permissions", icon: TableIcon },
  { to: "/account/company", label: "Company SSO", icon: BriefcaseBusinessIcon, adminOnly: true },
  { to: "/account/plan", label: "Plan & Usage", icon: GaugeIcon, adminOnly: true },
  { to: "/account/alerts", label: "Alert Channels", icon: BellIcon, adminOnly: true },
  { to: "/account/data", label: "Your Data", icon: HardDriveIcon },
  { to: "/account/export", label: "Data Export", icon: DownloadIcon, adminOnly: true },
  { to: "/account/organisations", label: "Organisations", icon: Building2Icon, operatorOnly: true },
];

const SUPPORT_ITEMS: readonly RouteItem[] = [
  { to: "/start", label: "First Steps", icon: ListChecksIcon },
  { to: "/help", label: "Help", icon: CircleHelpIcon },
  { to: "/status", label: "System Status", icon: ActivityIcon },
  { to: "/welcome", label: "Landing Preview", icon: CompassIcon },
];

export function AppSidebar() {
  const path = usePath();
  const { setOpenMobile } = useSidebar();
  const session = useSession().data;
  const isAdmin = useIsAdmin();
  const isOperator = Boolean(session?.operator && session.required);
  const unreadAlerts = useUnreadAlerts();

  const assistant = useAssistantView();
  const goals = useGoalsView();
  const [, setView] = useQueryState("view");

  const leftTab = usePreferences((state) => state.leftTab);
  const dockTab = usePreferences((state) => state.dockTab);
  const rightTab = usePreferences((state) => state.rightTab);

  const onWorkspace = isWorkspacePath(path);
  const onDesk = onWorkspace && !assistant.isOpen && !goals.isOpen;

  const isPanelActive = (panel: AnyPanel) =>
    onDesk && (leftTab === panel || dockTab === panel || rightTab === panel);

  const handleRouteClick = (
    event: MouseEvent<HTMLAnchorElement>,
    to: string,
    action?: () => void,
  ) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (action) action();
    else navigate(to);
    setOpenMobile(false);
  };

  const handlePanelClick = (panel: AnyPanel) => {
    useIntents.getState().openPanel(panel);
    if (onWorkspace) {
      if (assistant.isOpen || goals.isOpen) void setView(null);
      focusPanel(placeOf(panel).panel);
    } else {
      navigate(`/workspace?panel=${panel}`);
    }
    setOpenMobile(false);
  };

  const isRouteActive = (to: string) => {
    if (to === "/help") return path === "/help" || path.startsWith("/help/");
    return path === to;
  };

  const workspaceBase = path === "/" ? "/" : "/workspace";

  return (
    <Sidebar collapsible="icon" aria-label="Primary navigation">
      <SidebarHeader className="flex h-(--header-h) shrink-0 justify-center border-b border-sidebar-border px-2.5 py-0">
        <a
          href="/workspace"
          onClick={(event) =>
            handleRouteClick(
              event,
              workspaceBase,
              onWorkspace ? () => void setView(null) : () => navigate("/workspace"),
            )
          }
          className="flex items-center gap-2.5 rounded-md px-1 py-0.5 outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring"
        >
          <span
            aria-hidden
            className="grid size-7 shrink-0 place-items-center rounded-md bg-sidebar-primary font-mono text-xs font-bold tracking-tighter text-sidebar-primary-foreground"
          >
            TH
          </span>
          <span className="grid min-w-0 group-data-[collapsible=icon]:hidden">
            <span className="truncate text-sm leading-tight font-semibold">Trading harness</span>
            <span className="truncate text-2xs text-muted-foreground">NSE · BSE Paper Desk</span>
          </span>
        </a>
      </SidebarHeader>

      <SidebarContent className="py-1">
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              <SidebarMenuItem>
                <SidebarMenuButton asChild isActive={onDesk} tooltip="Trading Desk">
                  <a
                    href={workspaceBase}
                    onClick={(event) =>
                      handleRouteClick(
                        event,
                        workspaceBase,
                        onWorkspace ? () => void setView(null) : () => navigate("/workspace"),
                      )
                    }
                  >
                    <LayoutGridIcon aria-hidden />
                    <span>Trading Desk</span>
                  </a>
                </SidebarMenuButton>
              </SidebarMenuItem>
              <SidebarMenuItem>
                <SidebarMenuButton
                  asChild
                  isActive={onWorkspace && assistant.isOpen}
                  tooltip="Assistant"
                >
                  <a
                    href={`${workspaceBase}?view=assistant`}
                    onClick={(event) =>
                      handleRouteClick(
                        event,
                        `${workspaceBase}?view=assistant`,
                        onWorkspace ? assistant.open : () => navigate("/workspace?view=assistant"),
                      )
                    }
                  >
                    <SparklesIcon aria-hidden />
                    <span>Assistant</span>
                  </a>
                </SidebarMenuButton>
              </SidebarMenuItem>
              <SidebarMenuItem>
                <SidebarMenuButton
                  asChild
                  isActive={onWorkspace && goals.isOpen}
                  tooltip="Autonomous Goals"
                >
                  <a
                    href={`${workspaceBase}?view=goals`}
                    onClick={(event) =>
                      handleRouteClick(
                        event,
                        `${workspaceBase}?view=goals`,
                        onWorkspace ? goals.open : () => navigate("/workspace?view=goals"),
                      )
                    }
                  >
                    <TargetIcon aria-hidden />
                    <span>Autonomous Goals</span>
                  </a>
                </SidebarMenuButton>
              </SidebarMenuItem>
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarSeparator />

        <SidebarGroup>
          <SidebarGroupLabel>Markets & Trading</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {MARKETS_AND_TRADING.map(({ panel, label, icon: Icon }) => (
                <SidebarMenuItem key={panel}>
                  <SidebarMenuButton
                    isActive={isPanelActive(panel)}
                    tooltip={label}
                    onClick={() => handlePanelClick(panel)}
                  >
                    <Icon aria-hidden />
                    <span>{label}</span>
                  </SidebarMenuButton>
                  {panel === "alerts" && unreadAlerts !== null && unreadAlerts > 0 && (
                    <SidebarMenuBadge>{unreadAlerts}</SidebarMenuBadge>
                  )}
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarSeparator />

        <SidebarGroup>
          <SidebarGroupLabel>Intelligence & Ops</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {INTELLIGENCE_AND_OPS.filter((item) => !item.adminOnly || isAdmin).map(
                ({ panel, label, icon: Icon }) => (
                  <SidebarMenuItem key={panel}>
                    <SidebarMenuButton
                      isActive={isPanelActive(panel)}
                      tooltip={label}
                      onClick={() => handlePanelClick(panel)}
                    >
                      <Icon aria-hidden />
                      <span>{label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ),
              )}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarSeparator />

        <SidebarGroup>
          <SidebarGroupLabel>Settings</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {SETTINGS_ITEMS.filter((item) => !item.operatorOnly || isOperator).map(
                ({ to, label, icon: Icon, adminOnly }) => {
                  const locked = Boolean(adminOnly) && !isAdmin;
                  return (
                    <SidebarMenuItem key={to}>
                      <SidebarMenuButton asChild isActive={isRouteActive(to)} tooltip={label}>
                        <a href={to} onClick={(event) => handleRouteClick(event, to)}>
                          <Icon aria-hidden />
                          <span>{label}</span>
                          {locked && (
                            <LockIcon
                              aria-hidden
                              className="ml-auto size-3 shrink-0 text-muted-foreground group-data-[collapsible=icon]:hidden"
                            />
                          )}
                        </a>
                      </SidebarMenuButton>
                    </SidebarMenuItem>
                  );
                },
              )}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>

        <SidebarSeparator />

        <SidebarGroup>
          <SidebarGroupLabel>Onboarding & Support</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {SUPPORT_ITEMS.map(({ to, label, icon: Icon }) => (
                <SidebarMenuItem key={to}>
                  <SidebarMenuButton asChild isActive={isRouteActive(to)} tooltip={label}>
                    <a href={to} onClick={(event) => handleRouteClick(event, to)}>
                      <Icon aria-hidden />
                      <span>{label}</span>
                    </a>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>

      <SidebarFooter className="border-t border-sidebar-border px-3 py-2 group-data-[collapsible=icon]:hidden">
        <p className="text-2xs text-muted-foreground">Paper trading only · Live orders off</p>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
