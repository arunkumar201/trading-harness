import type { ComponentProps } from "react";

import { navigate } from "@/lib/route";
import { cn } from "@/lib/utils";

/** A link to another screen of the app. A new tab and "copy link" work as for any other link. */
export function PlaceLink({
  to,
  className,
  plain = false,
  ...props
}: { to: string; /** Without the look of a link. */ plain?: boolean } & Omit<
  ComponentProps<"a">,
  "href" | "onClick"
>) {
  return (
    // oxlint-disable-next-line jsx-a11y/anchor-has-content
    <a
      {...props}
      href={to}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey) return;
        event.preventDefault();
        navigate(to);
      }}
      className={cn(
        "rounded-xs outline-none focus-visible:ring-2 focus-visible:ring-ring",
        !plain && "text-link underline decoration-primary underline-offset-2 hover:no-underline",
        className,
      )}
    />
  );
}
