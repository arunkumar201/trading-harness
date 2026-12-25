import {
  ArrowRightIcon,
  BookOpenIcon,
  HouseIcon,
  LayoutGridIcon,
  LogInIcon,
  TagIcon,
} from "lucide-react";

import { PlaceLink } from "@/components/place-link";

import { useSiteCta } from "../kit";

/** The bar under the thumb on a phone. */
export function BottomBar({ path }: { path: string }) {
  const { primary, signedIn } = useSiteCta();
  const places = [
    { to: "/welcome", label: "Home", icon: HouseIcon, here: path === "/" || path === "/welcome" },
    {
      to: "/features",
      label: "Features",
      icon: LayoutGridIcon,
      here: path.startsWith("/features"),
    },
    { to: "/pricing", label: "Pricing", icon: TagIcon, here: path === "/pricing" },
    { to: "/docs", label: "Docs", icon: BookOpenIcon, here: path === "/docs" },
    {
      to: primary.to,
      label: signedIn ? "Workspace" : "Sign in",
      icon: signedIn ? ArrowRightIcon : LogInIcon,
      here: false,
    },
  ];
  return (
    <nav
      aria-label="Quick links"
      className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-border bg-card pb-[env(safe-area-inset-bottom)] md:hidden"
    >
      {places.map(({ to, label, icon: Icon, here }) => (
        <PlaceLink
          key={label}
          to={to}
          plain
          aria-current={here ? "page" : undefined}
          className="flex min-h-14 flex-col items-center justify-center gap-1 text-xs text-muted-foreground aria-[current=page]:text-foreground aria-[current=page]:[&>svg]:text-primary"
        >
          <Icon aria-hidden className="size-5" strokeWidth={1.75} />
          {label}
        </PlaceLink>
      ))}
    </nav>
  );
}
