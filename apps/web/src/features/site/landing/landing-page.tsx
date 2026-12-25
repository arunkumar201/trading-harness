import { CtaBand } from "../kit";
import { Audience } from "./audience";
import { Controls } from "./controls";
import { ProductDemo } from "./demo/product-demo";
import { Faq } from "./faq";
import { FeaturePreviews } from "./feature-previews";
import { Hero } from "./hero";
import { HowItWorks } from "./how-it-works";
import { Leads } from "./leads";
import { Markets } from "./markets";
import { Today } from "./today";

export function LandingPage() {
  return (
    <>
      <Hero />
      <ProductDemo />
      <HowItWorks />
      <Leads />
      <FeaturePreviews />
      <Markets />
      <Controls />
      <Audience />
      <Today />
      <Faq />
      <CtaBand
        title="Try your next idea with practice money."
        lead="It runs on sample prices with no keys, and says so on every screen that shows them."
      />
    </>
  );
}
