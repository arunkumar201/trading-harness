import { MenuIcon } from "lucide-react";
import { useState } from "react";

import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";

import { useSiteCta } from "../kit";
import { COLUMNS } from "./links";

export function PhoneMenu({ path }: { path: string }) {
  const { primary, secondary } = useSiteCta();
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="outline"
          size="icon"
          className="size-11 lg:hidden"
          aria-label="Open the menu"
        >
          <MenuIcon aria-hidden />
        </Button>
      </SheetTrigger>
      <SheetContent
        side="right"
        className="w-[85vw] overflow-y-auto"
        // Any link closes it, also the one to the page you are on.
        onClick={(event) => {
          if ((event.target as HTMLElement).closest("a")) setOpen(false);
        }}
      >
        <SheetHeader>
          <SheetTitle>Menu</SheetTitle>
        </SheetHeader>
        <div className="grid gap-2 px-4">
          <Button asChild size="lg" className="h-11">
            <PlaceLink to={primary.to} plain>
              {primary.label}
            </PlaceLink>
          </Button>
          <Button asChild size="lg" variant="outline" className="h-11">
            <PlaceLink to={secondary.to} plain>
              {secondary.label}
            </PlaceLink>
          </Button>
        </div>
        <nav aria-label="All pages" className="grid gap-6 px-4 pb-8">
          {COLUMNS.map(({ title, links }) => (
            <div key={title} className="grid gap-1">
              <p className="text-sm font-semibold">{title}</p>
              {links.map((link) => (
                <PlaceLink
                  key={link.to}
                  to={link.to}
                  plain
                  aria-current={path === link.to ? "page" : undefined}
                  className="flex min-h-11 items-center text-base text-muted-foreground hover:text-foreground aria-[current=page]:text-foreground"
                >
                  {link.title}
                </PlaceLink>
              ))}
            </div>
          ))}
        </nav>
      </SheetContent>
    </Sheet>
  );
}
