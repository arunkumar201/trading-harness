import { MinusIcon } from "lucide-react";
import { useId } from "react";

import { PlaceLink } from "@/components/place-link";
import { cn } from "@/lib/utils";

import { FEATURES, SOLUTIONS } from "../catalog";
import { Actions, CtaBand, Section, Window, WRAP } from "../kit";
import { NotFoundPage } from "../resources";
import { FeatureRows } from "./feature-rows";
import { PREVIEWS } from "./previews";
import { SOLUTION_CONTENT } from "./solutions";

const titleOf = (slug: string) => FEATURES.find((one) => one.slug === slug)?.title ?? slug;

export function SolutionPage({ slug }: { slug: string }) {
  const heading = useId();
  const solution = SOLUTIONS.find((one) => one.slug === slug);
  const content = SOLUTION_CONTENT[slug];
  const first = content?.features[0] ?? "";
  const Preview = PREVIEWS[first];
  if (!solution || !content || !Preview) return <NotFoundPage />;
  return (
    <>
      <section aria-labelledby={heading} className="site-grid border-b border-border">
        <div className={cn(WRAP, "grid items-center gap-10 py-14 lg:grid-cols-2 lg:py-20")}>
          <div className="grid min-w-0 gap-5">
            <h1
              id={heading}
              className="text-4xl font-semibold tracking-[-0.035em] text-balance sm:text-5xl"
            >
              {content.headline}
            </h1>
            <p className="max-w-[54ch] text-lg text-muted-foreground">{content.lead}</p>
            <Actions />
          </div>
          <Window title={titleOf(first)}>
            <Preview />
          </Window>
        </div>
      </section>

      <Section title={`What gets in the way for ${solution.title.toLowerCase()}`}>
        <ul className="grid gap-4 lg:grid-cols-3">
          {content.answers.map(([problem, answer, feature]) => (
            <li
              key={problem}
              className="grid content-start gap-4 rounded-2xl border border-border bg-card p-6"
            >
              <h3 className="text-lg font-semibold text-balance">{problem}</h3>
              <p className="text-muted-foreground">{answer}</p>
              <PlaceLink
                to={`/features/${feature}`}
                plain
                className="flex min-h-11 items-center self-end font-medium underline decoration-primary underline-offset-4"
              >
                {titleOf(feature)}
              </PlaceLink>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="A first week with it" className="border-y border-border bg-card/50">
        <ol className="grid gap-8 sm:grid-cols-2 lg:grid-cols-4">
          {content.steps.map(([title, text], index) => (
            <li key={title} className="grid content-start gap-2 border-t border-border pt-4">
              <span aria-hidden className="num text-sm text-muted-foreground">
                Step {index + 1}
              </span>
              <h3 className="font-semibold">{title}</h3>
              <p className="text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>
      </Section>

      <Section title="What answers it">
        <FeatureRows
          features={content.features.flatMap((id) => FEATURES.filter((one) => one.slug === id))}
        />
      </Section>

      <Section title="Good to know first" className="pt-0 lg:pt-0">
        <ul className="grid max-w-3xl gap-3">
          {content.limits.map((line) => (
            <li key={line} className="flex gap-3">
              <MinusIcon aria-hidden className="mt-1.5 size-4 shrink-0 text-muted-foreground" />
              {line}
            </li>
          ))}
        </ul>
        <nav aria-label="Other solutions" className="flex flex-wrap gap-3">
          {SOLUTIONS.filter((one) => one.slug !== slug).map((one) => (
            <PlaceLink
              key={one.slug}
              to={`/solutions/${one.slug}`}
              plain
              className="flex min-h-11 items-center rounded-full border border-border px-5 text-muted-foreground hover:border-primary hover:text-foreground"
            >
              For {one.title.toLowerCase()}
            </PlaceLink>
          ))}
        </nav>
      </Section>

      <CtaBand
        title="Start on sample data"
        lead="Look around first. Connect real sources when you are ready."
      />
    </>
  );
}
