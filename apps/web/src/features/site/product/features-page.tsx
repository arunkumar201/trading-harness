import { FEATURES } from "../catalog";
import { CtaBand, PageHero, Section } from "../kit";
import { FeatureRows } from "./feature-rows";

export function FeaturesPage() {
  const soon = FEATURES.filter(({ status }) => status === "soon");
  return (
    <>
      <PageHero
        title="Everything in the workspace"
        lead="What each part does and what it does not. Each page has a preview with made-up sample data."
      />
      <Section title="Works today">
        <FeatureRows features={FEATURES.filter(({ status }) => status === "now")} />
      </Section>
      {soon.length > 0 && (
        <Section
          title="Coming"
          lead="Built in changes that are not released yet."
          className="pt-0 lg:pt-0"
        >
          <FeatureRows features={soon} />
        </Section>
      )}
      <CtaBand
        title="Try it with practice money"
        lead="No key is needed to look around on sample data."
      />
    </>
  );
}
