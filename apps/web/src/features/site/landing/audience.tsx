import { ArrowRightIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";

import { SOLUTIONS } from "../catalog";
import { Section } from "../kit";

export function Audience() {
  return (
    <Section id="for" title="Who it is for." className="border-t border-border bg-card/40">
      <ul className="border-b border-border">
        {SOLUTIONS.map(({ slug, title, blurb }) => (
          <li key={slug} className="border-t border-border">
            <PlaceLink
              to={`/solutions/${slug}`}
              plain
              className="group flex min-h-20 items-center gap-4 py-4"
            >
              <span className="grid min-w-0 flex-1 gap-1 md:grid-cols-[1fr_1.4fr] md:items-baseline md:gap-8">
                <span className="text-2xl font-semibold tracking-tight">{title}</span>
                <span className="text-muted-foreground">{blurb}</span>
              </span>
              <ArrowRightIcon
                aria-hidden
                className="size-5 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-1 group-hover:text-primary"
              />
            </PlaceLink>
          </li>
        ))}
      </ul>
    </Section>
  );
}
