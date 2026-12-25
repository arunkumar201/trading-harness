import { PlaceLink } from "@/components/place-link";

import type { Feature } from "../catalog";
import { StatusTag } from "../kit";

/** Features as rows: what each does, and whether it works today. */
export function FeatureRows({ features }: { features: readonly Feature[] }) {
  return (
    <ul className="grid gap-x-10 md:grid-cols-2">
      {features.map(({ slug, title, blurb, status, icon: Icon }) => (
        <li key={slug} className="border-b border-border">
          <PlaceLink to={`/features/${slug}`} plain className="group flex items-start gap-4 py-5">
            <Icon aria-hidden className="mt-1 size-5 shrink-0 text-primary" strokeWidth={1.75} />
            <span className="grid min-w-0 gap-1">
              <span className="flex flex-wrap items-center gap-2 font-semibold group-hover:underline">
                {title}
                <StatusTag status={status} />
              </span>
              <span className="text-muted-foreground">{blurb}</span>
            </span>
          </PlaceLink>
        </li>
      ))}
    </ul>
  );
}
