import { ChevronRightIcon, LockIcon } from "lucide-react";
import type { MouseEvent, ReactNode } from "react";

import { useUnreadAlerts } from "@/api/tool-queries";
import { useIsAdmin } from "@/api/roles";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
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
import { isWorkspacePath, usePath } from "@/lib/route";

import { useNavGroups, type NavGroup, type NavItem, type Place } from "./nav-items";
import { usePreferences } from "./preferences";
import { useGoTo } from "./use-go-to";

const hrefOf = (place: Place): string => {
  if ("to" in place) return place.to;
  if ("panel" in place) return `/workspace?panel=${place.panel}`;
  return place.view === "desk" ? "/workspace" : `/workspace?view=${place.view}`;
};

export function AppSidebar() {
  const path = usePath();
  const { setOpenMobile, state, isMobile } = useSidebar();
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const goTo = useGoTo();
  const groups = useNavGroups();
  const hidden = usePreferences((preferences) => preferences.navHidden);
  // The rail has no room for headings, so it shows every item.
  const isRail = state === "collapsed" && !isMobile;

  const onWorkspace = isWorkspacePath(path);
  const isHere = (place: Place) => {
    if ("panel" in place) return false;
    if ("to" in place) {
      if (place.to === "/help") return path === "/help" || path.startsWith("/help/");
      return path === place.to;
    }
    if (!onWorkspace) return false;
    if (place.view === "desk") return !assistant.isOpen && !goals.isOpen;
    return place.view === "assistant" ? assistant.isOpen : goals.isOpen;
  };

  const go = (place: Place) => {
    goTo(place);
    setOpenMobile(false);
  };
  const follow = (event: MouseEvent<HTMLAnchorElement>, place: Place) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    go(place);
  };

  const shown = groups
    .map((group) => ({ ...group, items: group.items.filter(({ id }) => !hidden.includes(id)) }))
    .filter(({ items }) => items.length > 0);

  return (
    <Sidebar collapsible="icon" aria-label="Primary navigation">
      <SidebarHeader className="flex h-(--header-h) shrink-0 justify-center border-b border-sidebar-border px-2.5 py-0">
        <a
          href="/workspace"
          onClick={(event) => follow(event, { view: "desk" })}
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
        {shown.map((group, index) => (
          <div key={group.id}>
            {index > 0 && <SidebarSeparator />}
            <Group group={group} isRail={isRail} isHere={group.items.some((i) => isHere(i.place))}>
              {group.items.map((item) => (
                <Item
                  key={item.id}
                  item={item}
                  isActive={isHere(item.place)}
                  onGo={go}
                  onFollow={follow}
                />
              ))}
            </Group>
          </div>
        ))}
      </SidebarContent>

      <SidebarFooter className="border-t border-sidebar-border px-3 py-2 group-data-[collapsible=icon]:hidden">
        <p className="text-2xs text-muted-foreground">Paper trading only · Live orders off</p>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}

/** A heading that folds its items away. The group of the current page stays open. */
function Group({
  group: { id, title, icon: Icon, closed = false },
  isRail,
  isHere,
  children,
}: {
  group: NavGroup;
  isRail: boolean;
  isHere: boolean;
  children: ReactNode;
}) {
  const kept = usePreferences((state) => state.navOpen[id]);
  const setNavOpen = usePreferences((state) => state.setNavOpen);
  const open = isRail || isHere || (kept ?? !closed);
  return (
    <Collapsible open={open} onOpenChange={(next) => !isHere && setNavOpen(id, next)} asChild>
      <SidebarGroup>
        {!isRail && (
          <SidebarGroupLabel asChild>
            <CollapsibleTrigger
              aria-disabled={isHere || undefined}
              className="group/heading w-full gap-2 hover:bg-sidebar-accent"
            >
              <Icon aria-hidden />
              <span className="truncate">{title}</span>
              <ChevronRightIcon
                aria-hidden
                className="ml-auto transition-transform duration-200 group-data-[state=open]/heading:rotate-90"
              />
            </CollapsibleTrigger>
          </SidebarGroupLabel>
        )}
        <CollapsibleContent>
          <SidebarGroupContent>
            <SidebarMenu>{children}</SidebarMenu>
          </SidebarGroupContent>
        </CollapsibleContent>
      </SidebarGroup>
    </Collapsible>
  );
}

function Item({
  item: { id, label, icon: Icon, place, adminOnly },
  isActive,
  onGo,
  onFollow,
}: {
  item: NavItem;
  isActive: boolean;
  onGo: (place: Place) => void;
  onFollow: (event: MouseEvent<HTMLAnchorElement>, place: Place) => void;
}) {
  const isAdmin = useIsAdmin();
  const unread = useUnreadAlerts();
  const content = (
    <>
      <Icon aria-hidden />
      <span>{label}</span>
    </>
  );
  return (
    <SidebarMenuItem>
      {"panel" in place ? (
        <SidebarMenuButton tooltip={label} onClick={() => onGo(place)}>
          {content}
        </SidebarMenuButton>
      ) : (
        <SidebarMenuButton asChild isActive={isActive} tooltip={label}>
          <a href={hrefOf(place)} onClick={(event) => onFollow(event, place)}>
            {content}
            {adminOnly && !isAdmin && (
              <>
                <LockIcon
                  aria-hidden
                  className="ml-auto size-3 shrink-0 text-muted-foreground group-data-[collapsible=icon]:hidden"
                />
                <span className="sr-only">(for admins)</span>
              </>
            )}
          </a>
        </SidebarMenuButton>
      )}
      {id === "alerts" && unread !== null && unread > 0 && (
        <SidebarMenuBadge>{unread}</SidebarMenuBadge>
      )}
    </SidebarMenuItem>
  );
}
