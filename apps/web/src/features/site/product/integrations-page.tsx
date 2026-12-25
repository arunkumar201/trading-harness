import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { CtaBand, PageHero, Section } from "../kit";
import { INTEGRATIONS } from "./integrations";

const CONNECTING = [
  ["Start on samples", "The app runs with no key and no account elsewhere."],
  ["Add what you need", "Keys go in the server's settings. Alert targets are added by an admin."],
  ["Check it works", "The status page shows which parts answer and how old the data is."],
] as const;

export function IntegrationsPage() {
  return (
    <>
      <PageHero
        title="What it connects to"
        lead="The app runs on sample data with nothing connected. Add services when you need them."
      >
        <nav aria-label="Kinds of connection" className="flex flex-wrap gap-2">
          {INTEGRATIONS.map(({ id, title }) => (
            <a
              key={id}
              href={`#${id}`}
              className="flex min-h-11 items-center rounded-full border border-border bg-card px-4 text-sm font-medium hover:border-primary"
            >
              {title}
            </a>
          ))}
        </nav>
      </PageHero>

      {INTEGRATIONS.map(({ id, title, lead, items }, index) => (
        <Section
          key={id}
          id={id}
          title={title}
          lead={lead}
          className={cn("scroll-mt-16 py-12 lg:py-16", index % 2 === 1 && "bg-card/50")}
        >
          <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {items.map(({ name, does, setup }) => (
              <li
                key={name}
                className="grid grid-rows-[auto_1fr_auto] gap-3 rounded-2xl border border-border bg-card p-6"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-lg font-semibold">{name}</h3>
                  <Badge variant={setup ? "outline" : "up"}>
                    {setup ? "Needs setup" : "Built in"}
                  </Badge>
                </div>
                <p className="text-muted-foreground">{does}</p>
                {setup && (
                  <p className="border-t border-border pt-3 text-sm text-muted-foreground">
                    {setup}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </Section>
      ))}

      <Section title="How connecting works">
        <ol className="grid gap-8 md:grid-cols-3">
          {CONNECTING.map(([title, text]) => (
            <li key={title} className="grid content-start gap-2 border-t border-border pt-4">
              <h3 className="font-semibold">{title}</h3>
              <p className="text-muted-foreground">{text}</p>
            </li>
          ))}
        </ol>
      </Section>

      <CtaBand
        title="Start with nothing connected"
        lead="Every screen works on sample data first."
      />
    </>
  );
}
