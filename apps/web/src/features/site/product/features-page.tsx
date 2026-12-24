import { FEATURES } from "../catalog";
import { CtaBand, PageHero, Section } from "../kit";
import { FeatureRows } from "./feature-rows";

export function FeaturesPage() {
  return (
    <>
      <PageHero
        title="Everything in the workspace"
        lead="What works today, and what is still coming. Each page has a preview with made-up sample data."
      />
      <Section title="Works today">
        <FeatureRows features={FEATURES.filter(({ status }) => status === "now")} />
      </Section>
      <Section
        title="Coming"
        lead="Built in changes that are not released yet."
        className="pt-0 lg:pt-0"
      >
        <FeatureRows features={FEATURES.filter(({ status }) => status === "soon")} />
      </Section>
      <CtaBand
        title="Try it with practice money"
        lead="No key is needed to look around on sample data."
      />
    </>
  );
}
