import { cn } from "@/lib/utils";

import { PlaceLink } from "./place-link";

/** Stands wherever a forecast shows. */
export function NotAdvice({ className }: { className?: string }) {
  return (
    <p className={cn("text-2xs text-muted-foreground", className)}>
      Estimates, often wrong. Information, not investment advice.{" "}
      <PlaceLink to="/legal/risk" className="text-inherit">
        Read the risk notice
      </PlaceLink>
    </p>
  );
}
