import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { WRAP } from "../kit";

const WAYS = [
  { to: "/features", label: "Features" },
  { to: "/docs", label: "Docs" },
  { to: "/status", label: "Status" },
];

export function NotFoundPage() {
  return (
    <div className="site-grid">
      <div className={cn(WRAP, "grid justify-items-start gap-5 py-24 lg:py-32")}>
        <p className="num text-7xl font-semibold text-foreground sm:text-8xl dark:text-primary">
          404
        </p>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Page not found</h1>
        <p className="max-w-[50ch] text-lg text-muted-foreground">
          There is no page at this address. It may have moved, or the link is mistyped.
        </p>
        <div className="flex flex-wrap gap-3">
          <Button asChild size="lg" className="h-11">
            <PlaceLink to="/welcome" plain>
              Go to the home page
            </PlaceLink>
          </Button>
          {WAYS.map(({ to, label }) => (
            <Button key={to} asChild size="lg" variant="outline" className="h-11">
              <PlaceLink to={to} plain>
                {label}
              </PlaceLink>
            </Button>
          ))}
        </div>
      </div>
    </div>
  );
}
