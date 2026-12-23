import { ExternalLinkIcon } from "lucide-react";
import type { ReactNode } from "react";

/** Give `href` through `safeUrl` or `nseUrl`. Without one the words stay, and nothing is linked. */
export function OutsideLink({ href, children }: { href: string | null; children: ReactNode }) {
  if (!href) return children;
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="rounded-xs underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
    >
      {children}
      <ExternalLinkIcon
        aria-hidden
        className="ml-1 inline size-3 align-baseline text-muted-foreground"
      />
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}
