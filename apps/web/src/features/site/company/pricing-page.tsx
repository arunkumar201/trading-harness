import { FilePenLineIcon } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

import { CtaBand, PageHero, Section } from "../kit";
import { LIMITS, PLANS } from "./plans";
import { Questions } from "./questions";

const QUESTIONS = [
  [
    "Can I pay for a plan now?",
    "No. There is no checkout, and no real billing provider is connected. Nothing on this site takes money.",
  ],
  [
    "When will prices be set?",
    "The owner of the product hasn’t chosen them yet. Until then every price on this page is a placeholder.",
  ],
  [
    "What happens at a limit?",
    "Where plans are on, the next use beyond a limit is refused with a message that says which limit it was. An operator of the server can give one organisation a limit of its own.",
  ],
  [
    "Does the evening brief use my plan?",
    "Each share it researches counts as one research run. Where plans are sold, the brief is off unless the server turns it on.",
  ],
  [
    "What if I run it on my own server?",
    "Without a billing provider there are no plans: one company on its own server, with no plan limits. Use is still counted, so you can see it.",
  ],
] as const;

export function PricingPage() {
  return (
    <>
      <PageHero
        title="Pricing"
        lead="Three plans are drafted in the app. Their prices are still to be set."
      >
        <Alert role="note" variant="sample" className="max-w-2xl border-dashed">
          <FilePenLineIcon aria-hidden />
          <AlertTitle>Prices are placeholders</AlertTitle>
          <AlertDescription>
            [Owner to fill in: prices, currency, taxes and what a renewal or a refund means.]
          </AlertDescription>
        </Alert>
      </PageHero>

      <Section title="Plans" lead="The limits are the current defaults and can change.">
        <ul className="grid gap-4 md:grid-cols-3">
          {PLANS.map(({ name, about, note }, at) => (
            <li
              key={name}
              className="grid content-start gap-4 rounded-2xl border border-border bg-card p-6"
            >
              <div className="grid gap-1">
                <h3 className="text-xl font-semibold">{name}</h3>
                <p className="text-sm text-muted-foreground">{about}</p>
              </div>
              <div>
                <p className="text-2xl font-semibold tracking-tight">Price not set</p>
                <p className="text-sm text-muted-foreground">{note}</p>
              </div>
              <ul className="grid gap-2 border-t border-border pt-4 text-sm">
                {LIMITS.map(([label, ...amounts]) => (
                  <li key={label} className="flex justify-between gap-3">
                    <span className="text-muted-foreground">{label}</span>
                    <span className="num font-medium">{amounts[at]}</span>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Side by side" className="border-t border-border">
        <div className="rounded-2xl border border-border bg-card p-2">
          <Table aria-label="Limits of each plan">
            <TableHeader>
              <TableRow>
                <TableHead>Limit</TableHead>
                {PLANS.map(({ name }) => (
                  <TableHead key={name} className="text-right">
                    {name}
                  </TableHead>
                ))}
              </TableRow>
            </TableHeader>
            <TableBody>
              {LIMITS.map(([label, ...amounts]) => (
                <TableRow key={label}>
                  <TableCell className="min-w-32 whitespace-normal">{label}</TableCell>
                  {amounts.map((amount, at) => (
                    <TableCell key={PLANS[at]?.name} className="num text-right">
                      {amount}
                    </TableCell>
                  ))}
                </TableRow>
              ))}
              <TableRow>
                <TableCell>Price</TableCell>
                {PLANS.map(({ name }) => (
                  <TableCell key={name} className="text-right">
                    Not set
                  </TableCell>
                ))}
              </TableRow>
            </TableBody>
          </Table>
        </div>
      </Section>

      <Section title="Questions about plans" className="border-t border-border">
        <Questions items={QUESTIONS} />
      </Section>

      <CtaBand
        title="Try it on sample data"
        lead="The app starts with no keys and says where its numbers are made up."
      />
    </>
  );
}
