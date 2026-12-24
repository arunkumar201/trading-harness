import type { ReactNode } from "react";

import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

/** A titled card section of an account or settings page. */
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
    <section aria-label={title}>
      <Card className="gap-4 py-5">
        <CardHeader>
          <CardTitle>
            <h2 className="text-base leading-snug font-semibold tracking-tight">{title}</h2>
          </CardTitle>
          {about && <CardDescription className="max-w-prose">{about}</CardDescription>}
          {aside && <CardAction>{aside}</CardAction>}
        </CardHeader>
        {children && <CardContent className="grid gap-4">{children}</CardContent>}
      </Card>
    </section>
  );
}
