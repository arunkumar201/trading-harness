import type { ReactNode } from "react";

/** A titled part of an account page. */
export function Section({
  title,
  about,
  aside,
  children,
}: {
  title: string;
  about?: ReactNode;
  aside?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <section aria-label={title} className="grid gap-4 rounded-lg border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="grid gap-1">
          <h2 className="font-medium">{title}</h2>
          {about && <div className="max-w-prose text-muted-foreground">{about}</div>}
        </div>
        {aside}
      </div>
      {children}
    </section>
  );
}
