import { useAssistantView } from "@/features/chat";
import { useGoalsView } from "@/features/goals";
import { cn } from "@/lib/utils";

/** The assistant's own pages. The schedules keep the address the goals always had. */
export function AssistantNav() {
  const assistant = useAssistantView();
  const goals = useGoalsView();
  const go = (show: () => void) => () => {
    goals.close();
    show();
  };
  const pages = [
    { name: "Chat", isOpen: assistant.isOpen && !assistant.page, show: go(assistant.open) },
    {
      name: "Instructions",
      isOpen: assistant.page === "instructions",
      show: go(assistant.openInstructions),
    },
    { name: "Tools", isOpen: assistant.page === "tools", show: go(assistant.openTools) },
    { name: "Skills", isOpen: assistant.page === "skills", show: go(assistant.openSkills) },
    { name: "Memory", isOpen: assistant.page === "memory", show: go(assistant.openMemory) },
    {
      name: "Approvals",
      isOpen: assistant.page === "approvals",
      show: go(assistant.openApprovals),
    },
    { name: "Schedules", isOpen: goals.isOpen, show: goals.isOpen ? () => {} : goals.open },
  ];
  return (
    <nav
      aria-label="Assistant pages"
      className="flex shrink-0 gap-1 overflow-x-auto border-b bg-background px-2 py-1.5"
    >
      {pages.map(({ name, isOpen, show }) => (
        <button
          key={name}
          type="button"
          aria-current={isOpen ? "page" : undefined}
          onClick={show}
          className={cn(
            "shrink-0 cursor-pointer rounded-md px-3 py-1.5 text-sm font-medium transition-[color,background-color,scale] duration-100 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/35 active:scale-[0.97] motion-reduce:active:scale-100",
            isOpen
              ? "bg-muted text-foreground"
              : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
          )}
        >
          {name}
        </button>
      ))}
    </nav>
  );
}
