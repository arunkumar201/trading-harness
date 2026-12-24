import { ArrowRightIcon, MinusIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";

import { FEATURES } from "../catalog";
import { Section, StatusTag } from "../kit";

const NOT_THERE = [
  ["A live price feed", "Prices are made up, or from the end of a day."],
  ["Real orders", "Nothing here can reach a broker or an exchange."],
  ["Open sign-up", "An admin adds you, or sends you an invitation link."],
  ["Set prices", "No plan has a price."],
] as const;

export function Today() {
  return (
    <Section
      id="today"
      title="What works today, and what does not."
      className="border-t border-border"
    >
      <div className="grid gap-10 lg:grid-cols-[2fr_1fr]">
        <div className="grid content-start gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="text-xl font-semibold tracking-tight">In the app today</h3>
            <StatusTag status="now" />
          </div>
          <p className="text-sm text-muted-foreground">
            They run on sample data until a real source is connected. Some need an AI model key.
          </p>
          <ul aria-label="In the app today" className="grid grid-cols-2 gap-x-4 sm:gap-x-8">
            {FEATURES.filter(({ status }) => status === "now").map(({ slug, title }) => (
              <li key={slug} className="border-t border-border">
                <PlaceLink
                  to={`/features/${slug}`}
                  plain
                  className="group flex min-h-12 items-center justify-between gap-2 py-2 font-medium underline-offset-4 hover:underline"
                >
                  {title}
                  <ArrowRightIcon
                    aria-hidden
                    className="size-4 shrink-0 text-muted-foreground group-hover:text-primary"
                  />
                </PlaceLink>
              </li>
            ))}
          </ul>
        </div>
        <div className="grid content-start gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <h3 className="text-xl font-semibold tracking-tight">Not there</h3>
            <Badge variant="outline">Not in the app</Badge>
          </div>
          <ul aria-label="Not there" className="grid">
            {NOT_THERE.map(([title, note]) => (
              <li key={title} className="flex gap-3 border-t border-border py-3">
                <MinusIcon aria-hidden className="mt-1 size-4 shrink-0 text-muted-foreground" />
                <span className="grid">
                  <span className="font-medium">{title}</span>
                  <span className="text-sm text-muted-foreground">{note}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </Section>
  );
}
