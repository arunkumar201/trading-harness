import { BugIcon, MailIcon, ShieldAlertIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";

import { REPOSITORY_URL } from "../catalog";
import { CtaBand, PageHero, Section } from "../kit";
import { TEXT_LINK } from "./links";

const CARD = "grid content-start gap-3 rounded-2xl border border-border bg-card p-6";

export function ContactPage() {
  return (
    <>
      <PageHero title="Contact" lead="How to report a problem or ask for something today." />

      <Section title="Ways to reach us">
        <ul className="grid gap-4 md:grid-cols-3">
          <li className={CARD}>
            <BugIcon aria-hidden className="size-6 text-primary" strokeWidth={1.75} />
            <h3 className="text-lg font-semibold">Problems and ideas</h3>
            <p className="text-muted-foreground">
              Open an issue on GitHub. Issues are public, so leave out names, keys and anything
              about your account.
            </p>
            <a
              href={`${REPOSITORY_URL}/issues`}
              target="_blank"
              rel="noreferrer"
              className={`inline-flex min-h-11 items-center justify-self-start ${TEXT_LINK}`}
            >
              Open GitHub issues
            </a>
          </li>
          <li className={CARD}>
            <ShieldAlertIcon aria-hidden className="size-6 text-primary" strokeWidth={1.75} />
            <h3 className="text-lg font-semibold">Security reports</h3>
            <p className="text-muted-foreground">
              Don’t post the details of a security flaw in a public issue. A private way to report
              one has not been set up yet.
            </p>
            <p className="text-sm">[Security contact to be added by the owner.]</p>
          </li>
          <li className={CARD}>
            <MailIcon aria-hidden className="size-6 text-primary" strokeWidth={1.75} />
            <h3 className="text-lg font-semibold">Company and sales</h3>
            <p className="text-muted-foreground">
              There is no sales or support address yet, and no form that would send one.
            </p>
            <p className="text-sm">[contact address]</p>
          </li>
        </ul>
        <p className="text-muted-foreground">
          Trouble signing in? An admin of your workspace can help, or read the{" "}
          <PlaceLink to="/docs" plain className={TEXT_LINK}>
            docs
          </PlaceLink>
          .
        </p>
      </Section>

      <CtaBand title="Need an account?" lead="Accounts are given out by an admin of a workspace." />
    </>
  );
}
