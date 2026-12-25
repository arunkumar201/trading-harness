import { CheckIcon, MinusIcon } from "lucide-react";

import { FEATURES } from "../catalog";
import { Actions, CtaBand, PageHero, Section, StatusTag, Window, WRAP } from "../kit";
import { NotFoundPage } from "../resources";
import { CONTENT } from "./feature-content";
import { FeatureRows } from "./feature-rows";
import { PREVIEWS } from "./previews";

export function FeaturePage({ slug }: { slug: string }) {
  const feature = FEATURES.find((one) => one.slug === slug);
  const content = CONTENT[slug];
  const Preview = PREVIEWS[slug];
  if (!feature || !content || !Preview) return <NotFoundPage />;
  const released = feature.status === "now";
  return (
    <>
      <PageHero title={feature.title} lead={content.lead}>
        <div>
          <StatusTag status={feature.status} />
          {!released && (
            <span className="ml-3 text-sm text-muted-foreground">Not released yet.</span>
          )}
        </div>
        {released && <Actions />}
      </PageHero>
      <div className={`${WRAP} grid gap-10 py-14 lg:grid-cols-[7fr_5fr] lg:gap-14`}>
        <Window
          title={released ? feature.title : `${feature.title}, planned`}
          className="self-start"
        >
          <Preview />
        </Window>
        <div className="grid content-start gap-8">
          <div className="grid gap-3">
            <h2 className="text-xl font-semibold">
              {released ? "What you can do" : "What it is meant to do"}
            </h2>
            <ul className="grid gap-3">
              {content.can.map((line) => (
                <li key={line} className="flex gap-3">
                  <CheckIcon aria-hidden className="mt-1 size-4 shrink-0 text-primary" />
                  {line}
                </li>
              ))}
            </ul>
          </div>
          <div className="grid gap-3">
            <h2 className="text-xl font-semibold">What it does not do</h2>
            <ul className="grid gap-3 text-muted-foreground">
              {content.cannot.map((line) => (
                <li key={line} className="flex gap-3">
                  <MinusIcon aria-hidden className="mt-1 size-4 shrink-0" />
                  {line}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
      <Section title="Related features" className="pt-0 lg:pt-0">
        <FeatureRows features={FEATURES.filter((one) => content.related.includes(one.slug))} />
      </Section>
      <CtaBand
        title="See it on your own screen"
        lead="Sample data is there from the first minute."
      />
    </>
  );
}
