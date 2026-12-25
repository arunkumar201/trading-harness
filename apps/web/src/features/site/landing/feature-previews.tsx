import { ArrowRightIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";

import { FEATURES } from "../catalog";
import { Section, StatusTag } from "../kit";
import { MOCKS } from "./mocks";

const hasMock = (slug: string): slug is keyof typeof MOCKS => slug in MOCKS;

/** Six features with a picture, and the rest as a list. */
export function FeaturePreviews() {
  return (
    <Section
      id="features"
      title="One place for research, testing and paper trading."
      lead="Each picture uses invented companies and numbers."
      className="border-t border-border"
    >
      <ul className="grid gap-5 md:grid-cols-2">
        {FEATURES.filter(({ slug }) => hasMock(slug)).map(
          ({ slug, title, blurb, status, icon: Icon }) => {
            const Mock = hasMock(slug) ? MOCKS[slug] : null;
            return (
              <li key={slug} className="min-w-0">
                <article className="grid h-full grid-rows-[auto_1fr_auto] gap-5 rounded-2xl border border-border bg-card p-5 sm:p-7">
                  <header className="grid gap-2">
                    <div className="flex flex-wrap items-center gap-3">
                      <Icon aria-hidden className="size-5 text-primary" strokeWidth={1.75} />
                      <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
                      <span className="flex w-full gap-2 sm:ml-auto sm:w-auto">
                        <StatusTag status={status} />
                        <Badge variant="sample">Sample</Badge>
                      </span>
                    </div>
                    <p className="text-muted-foreground">{blurb}</p>
                  </header>
                  <div className="content-start">{Mock && <Mock />}</div>
                  <PlaceLink
                    to={`/features/${slug}`}
                    plain
                    className="inline-flex min-h-11 w-fit items-center gap-2 text-sm font-semibold underline-offset-4 hover:underline"
                  >
                    More on {title.toLowerCase()}
                    <ArrowRightIcon aria-hidden className="size-4" />
                  </PlaceLink>
                </article>
              </li>
            );
          },
        )}
      </ul>
      <ul className="grid gap-x-10 border-t border-border md:grid-cols-2">
        {FEATURES.filter(({ slug }) => !hasMock(slug)).map(
          ({ slug, title, blurb, status, icon: Icon }) => (
            <li key={slug} className="min-w-0 border-b border-border">
              <PlaceLink
                to={`/features/${slug}`}
                plain
                className="flex min-h-16 items-center gap-4 py-3 transition-colors hover:text-foreground"
              >
                <Icon aria-hidden className="size-5 shrink-0 text-primary" strokeWidth={1.75} />
                <span className="grid min-w-0">
                  <span className="font-semibold">{title}</span>
                  <span className="text-sm text-muted-foreground">{blurb}</span>
                </span>
                <span className="ml-auto shrink-0">
                  <StatusTag status={status} />
                </span>
              </PlaceLink>
            </li>
          ),
        )}
      </ul>
    </Section>
  );
}
