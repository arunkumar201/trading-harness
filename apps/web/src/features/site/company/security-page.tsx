import { FilePenLineIcon, MinusIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

import { CtaBand, PageHero, Section } from "../kit";
import { CONTROLS, NOT_CLAIMED } from "./controls";
import { TEXT_LINK } from "./links";

export function SecurityPage() {
  return (
    <>
      <PageHero title="Security" lead="What the code does today, and what we don’t claim.">
        <Alert role="note" variant="sample" className="max-w-2xl border-dashed">
          <FilePenLineIcon aria-hidden />
          <AlertTitle>Draft, needs review</AlertTitle>
          <AlertDescription>
            The owner hasn’t reviewed this page. It describes the software, not a particular server.
          </AlertDescription>
        </Alert>
      </PageHero>

      <Section title="Controls in the app">
        <ul className="grid gap-x-10 md:grid-cols-2">
          {CONTROLS.map(({ title, items }) => (
            <li key={title} className="grid content-start gap-3 border-t border-border py-6">
              <h3 className="text-lg font-semibold">{title}</h3>
              <ul className="grid list-disc gap-2 pl-5 text-muted-foreground marker:text-primary">
                {items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="What we don’t claim" className="border-t border-border bg-card/50">
        <ul className="grid max-w-3xl gap-3">
          {NOT_CLAIMED.map((item) => (
            <li key={item} className="flex gap-3">
              <MinusIcon aria-hidden className="mt-1 size-4 shrink-0 text-muted-foreground" />
              {item}
            </li>
          ))}
        </ul>
        <p className="max-w-[62ch] text-muted-foreground">
          More on your data is in the{" "}
          <PlaceLink to="/legal/privacy" plain className={TEXT_LINK}>
            privacy notice
          </PlaceLink>
          . To report a problem, see{" "}
          <PlaceLink to="/contact" plain className={TEXT_LINK}>
            contact
          </PlaceLink>
          .
        </p>
      </Section>

      <CtaBand
        title="See the controls in the app"
        lead="Sign in, or ask an admin of a workspace for an invitation."
      />
    </>
  );
}
