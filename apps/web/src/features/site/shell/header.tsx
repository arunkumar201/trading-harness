import { MoonIcon, SunIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { usePreferences } from "@/workspace/preferences";
import { useDark } from "@/workspace/theme";

import { useSiteCta, WRAP } from "../kit";
import { DIRECT, FOR, PRODUCT } from "./links";
import { Logo } from "./logo";
import { Menu, NAV_ITEM } from "./menu";
import { PhoneMenu } from "./phone-menu";

function ThemeButton() {
  const dark = useDark();
  const setTheme = usePreferences((state) => state.setTheme);
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="size-11 lg:size-9"
      onClick={() => setTheme(dark ? "light" : "dark")}
      aria-label={dark ? "Use the light theme" : "Use the dark theme"}
    >
      {dark ? <SunIcon aria-hidden /> : <MoonIcon aria-hidden />}
    </Button>
  );
}

export function Header({ path }: { path: string }) {
  const { primary, secondary, signedIn } = useSiteCta();
  return (
    <header className="sticky top-0 z-30 border-b border-border bg-background/90 backdrop-blur-md">
      <div className={cn(WRAP, "flex h-16 items-center gap-2")}>
        <Logo />
        <nav aria-label="Main" className="ml-4 hidden items-center lg:flex xl:ml-6">
          <Menu label="Product" links={PRODUCT} current={path.startsWith("/features")} />
          <Menu label="Solutions" links={FOR} current={path.startsWith("/solutions")} />
          {DIRECT.map(({ to, title }) => (
            <Button key={to} asChild variant="ghost" className={NAV_ITEM}>
              <PlaceLink
                to={to}
                plain
                data-current={path === to}
                aria-current={path === to ? "page" : undefined}
              >
                {title}
              </PlaceLink>
            </Button>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <ThemeButton />
          {!signedIn && (
            // Between the desktop menu appearing and a wide screen there is no room for both buttons.
            <Button
              asChild
              variant="outline"
              className="hidden sm:inline-flex lg:hidden xl:inline-flex"
            >
              <PlaceLink to={secondary.to} plain>
                {secondary.label}
              </PlaceLink>
            </Button>
          )}
          <Button asChild className="hidden sm:inline-flex">
            <PlaceLink to={primary.to} plain>
              {primary.label}
            </PlaceLink>
          </Button>
          <PhoneMenu path={path} />
        </div>
      </div>
    </header>
  );
}
