import { ArrowRightIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";

import { FEATURES, type Status } from "../catalog";
import { Section, StatusTag } from "../kit";

const GROUPS: readonly { status: Status; title: string; note: string }[] = [
  {
    status: "now",
    title: "In the app today",
    note: "They run on sample data until a real source is connected. Some need an AI model key.",
  },
  {
    status: "soon",
    title: "Being built",
    note: "Written, but not yet part of the released app.",
  },
];

export function Today() {
  return (
    <Section
      id="today"
      title="What works today, and what is coming."
      className="border-t border-border"
    >
      <div className="grid gap-10 lg:grid-cols-[2fr_1fr]">
        {GROUPS.map(({ status, title, note }) => (
          <div key={status} className="grid content-start gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
              <StatusTag status={status} />
            </div>
            <p className="text-sm text-muted-foreground">{note}</p>
            <ul
              aria-label={title}
              className={status === "now" ? "grid grid-cols-2 gap-x-4 sm:gap-x-8" : "grid"}
            >
              {FEATURES.filter((feature) => feature.status === status).map(({ slug, ...one }) => (
                <li key={slug} className="border-t border-border">
                  <PlaceLink
                    to={`/features/${slug}`}
                    plain
                    className="group flex min-h-12 items-center justify-between gap-2 py-2 font-medium underline-offset-4 hover:underline"
                  >
                    {one.title}
                    <ArrowRightIcon
                      aria-hidden
                      className="size-4 shrink-0 text-muted-foreground group-hover:text-primary"
                    />
                  </PlaceLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Section>
  );
}
