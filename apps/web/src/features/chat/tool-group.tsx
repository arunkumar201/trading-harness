/** Zelvara's tool group (components/assistant-ui/tool-group.tsx). See apps/web/src/vendor/zelvara. */
import { useScrollLock } from "@assistant-ui/react";
import { ChevronDownIcon } from "lucide-react";
import { useRef, type ReactNode } from "react";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";

const ANIMATION_MS = 200;

/** A run of tool calls under one line that opens and closes without the page jumping. */
export function ToolGroup({
  label,
  open,
  onOpenChange,
  children,
}: {
  label: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const lockScroll = useScrollLock(box, ANIMATION_MS);
  return (
    <Collapsible
      ref={box}
      open={open}
      onOpenChange={(next) => {
        lockScroll();
        onOpenChange(next);
      }}
      className="rounded-lg border py-2"
    >
      <CollapsibleTrigger className="group flex w-full items-center gap-2 rounded-xs px-3 text-left text-xs font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
        <span className="grow">{label}</span>
        <ChevronDownIcon
          aria-hidden
          className="size-3.5 -rotate-90 transition-transform group-data-[state=open]:rotate-0 motion-reduce:transition-none"
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="mt-2 border-t px-3 pt-2">{children}</CollapsibleContent>
    </Collapsible>
  );
}
