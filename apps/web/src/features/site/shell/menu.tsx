import { ChevronDownIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { navigate } from "@/lib/route";
import { cn } from "@/lib/utils";

import type { MenuLink } from "./links";

/** A header item. The gold line under it marks the open menu or the page you are on. */
export const NAV_ITEM =
  "relative text-muted-foreground after:absolute after:inset-x-3 after:-bottom-3.5 after:h-0.5 after:bg-primary after:opacity-0 data-[current=true]:text-foreground data-[current=true]:after:opacity-100 data-[state=open]:text-foreground data-[state=open]:after:opacity-100";

/** A dropdown of pages: a title and one line for each. */
export function Menu({
  label,
  links,
  current,
}: {
  label: string;
  links: readonly MenuLink[];
  current: boolean;
}) {
  const [open, setOpen] = useState(false);
  return (
    <DropdownMenu open={open} onOpenChange={setOpen} modal={false}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" data-current={current} className={cn(NAV_ITEM, "group")}>
          {label}
          <ChevronDownIcon
            aria-hidden
            className="transition-transform group-data-[state=open]:rotate-180"
          />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" sideOffset={15} className="w-88 rounded-2xl p-2">
        {links.map(({ to, title, blurb }) => (
          <DropdownMenuItem key={to} asChild className="grid gap-0.5 rounded-xl px-3 py-2.5">
            <a
              href={to}
              onClick={(event) => {
                if (event.metaKey || event.ctrlKey || event.shiftKey) return;
                event.preventDefault();
                setOpen(false);
                navigate(to);
              }}
            >
              <span className="text-sm font-semibold">{title}</span>
              <span className="text-xs text-muted-foreground">{blurb}</span>
            </a>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
