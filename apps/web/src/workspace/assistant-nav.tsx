import {
  BrainIcon,
  CalendarClockIcon,
  ClipboardCheckIcon,
  MessageSquareIcon,
  ScrollTextIcon,
  SparklesIcon,
  WrenchIcon,
} from "lucide-react";

import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { cn } from "@/lib/utils";

/** On a phone the tabs scroll sideways, so the open one is brought into view. */
const reveal = (tab: HTMLButtonElement | null) =>
  // jsdom has no scrollIntoView.
  tab?.scrollIntoView?.({ block: "nearest", inline: "nearest" });

/** The assistant's own pages. The schedules keep the address the goals always had. */
export function AssistantNav() {
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const go = (show: () => void) => () => {
    goals.close();
    show();
  };
  const pages = [
    {
      name: "Chat",
      icon: MessageSquareIcon,
      isOpen: assistant.isOpen && !assistant.page,
      show: go(assistant.open),
    },
    {
      name: "Instructions",
      icon: ScrollTextIcon,
      isOpen: assistant.page === "instructions",
      show: go(assistant.openInstructions),
    },
    {
      name: "Tools",
      icon: WrenchIcon,
      isOpen: assistant.page === "tools",
      show: go(assistant.openTools),
    },
    {
      name: "Skills",
      icon: SparklesIcon,
      isOpen: assistant.page === "skills",
      show: go(assistant.openSkills),
    },
    {
      name: "Memory",
      icon: BrainIcon,
      isOpen: assistant.page === "memory",
      show: go(assistant.openMemory),
    },
    {
      name: "Approvals",
      icon: ClipboardCheckIcon,
      isOpen: assistant.page === "approvals",
      show: go(assistant.openApprovals),
    },
    {
      name: "Schedules",
      icon: CalendarClockIcon,
      isOpen: goals.isOpen,
      show: goals.isOpen ? () => {} : goals.open,
    },
  ];
  return (
    <nav
      aria-label="Assistant pages"
      className="flex shrink-0 gap-1 overflow-x-auto border-b bg-background px-2"
    >
      {pages.map(({ name, icon: Icon, isOpen, show }) => (
        <button
          key={name}
          ref={isOpen ? reveal : undefined}
          type="button"
          aria-current={isOpen ? "page" : undefined}
          onClick={show}
          className={cn(
            "flex shrink-0 cursor-pointer items-center gap-1.5 border-b-2 px-3 py-2.5 text-sm font-medium transition-colors duration-150 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/35 focus-visible:ring-inset",
            isOpen
              ? "border-primary text-foreground"
              : "border-transparent text-muted-foreground hover:text-foreground",
          )}
        >
          <Icon aria-hidden className="size-4" />
          {name}
        </button>
      ))}
    </nav>
  );
}
