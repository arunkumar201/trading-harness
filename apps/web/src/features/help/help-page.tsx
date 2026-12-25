import { ArrowRightIcon, SearchIcon, ShieldAlertIcon } from "lucide-react";
import { useId, useState } from "react";

import { useRefusal } from "@/api/roles";
import { PlaceLink } from "@/components/place-link";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { navigate } from "@/lib/route";
import { Shortcuts } from "@/workspace/shortcuts-dialog";

import { TOPICS, type Topic } from "./topics";

/** The list of topics with every key, or one topic. The address says which. */
export function HelpPage({ topic }: { topic: Topic | null }) {
  return topic ? <TopicPage topic={topic} /> : <Topics />;
}

const wordsOf = ({ title, lead, steps = [], good }: Topic) =>
  [title, lead, ...steps, ...good].join(" ").toLowerCase();

function Topics() {
  const id = useId();
  const [search, setSearch] = useState("");
  const asked = search.toLowerCase().split(/\s+/).filter(Boolean);
  const found = TOPICS.filter((topic) => {
    const words = wordsOf(topic);
    return asked.every((word) => words.includes(word));
  });
  return (
    <div className="grid gap-6">
      <div className="grid gap-3">
        <div className="grid max-w-sm gap-1.5">
          <Label htmlFor={id}>Search the help</Label>
          <div className="relative">
            <SearchIcon
              aria-hidden
              className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              id={id}
              type="search"
              placeholder="Search topics or shortcuts"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              className="pl-8"
            />
          </div>
        </div>
        <p role="status" className={found.length ? "sr-only" : "text-sm text-muted-foreground"}>
          {found.length
            ? `${found.length} topics`
            : "Nothing here has these words. Try another, or ask an admin of your workspace."}
        </p>
        {found.length > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2">
            {found.map(({ id: topic, title, lead }) => (
              <li key={topic}>
                <PlaceLink
                  plain
                  to={`/help/${topic}`}
                  className="group grid h-full content-start gap-1.5 rounded-xl border border-border bg-card p-4 shadow-2xs transition-colors hover:border-primary/40 hover:bg-accent/50"
                >
                  <span className="flex items-center justify-between gap-2 font-semibold text-foreground">
                    <span>{title}</span>
                    <ArrowRightIcon
                      aria-hidden
                      className="size-4 shrink-0 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:text-primary"
                    />
                  </span>
                  <span className="text-sm text-muted-foreground">{lead}</span>
                </PlaceLink>
              </li>
            ))}
          </ul>
        )}
      </div>
      <section aria-labelledby={`${id}-keys`}>
        <Card className="gap-4 py-5">
          <CardHeader>
            <CardTitle>
              <h2 id={`${id}-keys`} className="text-base font-semibold tracking-tight">
                Keyboard shortcuts
              </h2>
            </CardTitle>
            <CardDescription className="max-w-prose">
              In the workspace, press ? to see this list. No key places an order. The single keys
              can be turned off under Customize.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <Shortcuts />
          </CardContent>
        </Card>
      </section>
    </div>
  );
}

function TopicPage({ topic: { steps = [], good, open, role } }: { topic: Topic }) {
  const refusal = useRefusal(role ?? "viewer", "This");
  return (
    <div className="grid max-w-prose gap-6">
      {refusal && (
        <Alert role="note" variant="warning">
          <ShieldAlertIcon aria-hidden />
          <AlertDescription>{refusal}</AlertDescription>
        </Alert>
      )}
      <ol className="grid gap-3">
        {steps.map((step, index) => (
          <li
            key={step}
            className="flex items-start gap-3 rounded-lg border border-border bg-card px-4 py-3 text-sm text-foreground"
          >
            <span
              aria-hidden
              className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-secondary text-xs font-semibold text-secondary-foreground tabular-nums"
            >
              {index + 1}
            </span>
            <span className="leading-relaxed">{step}</span>
          </li>
        ))}
      </ol>
      <section aria-label="Good to know">
        <Card className="gap-3 py-4">
          <CardHeader>
            <CardTitle>
              <h2 className="text-base font-semibold tracking-tight">Good to know</h2>
            </CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="grid list-disc gap-1.5 pl-5 text-sm text-muted-foreground marker:text-muted-foreground">
              {good.map((fact) => (
                <li key={fact} className="pl-1">
                  {fact}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </section>
      <div className="flex flex-wrap items-center gap-4">
        {open && !refusal && (
          <Button onClick={() => navigate(open.to)}>
            {open.title}
            <ArrowRightIcon aria-hidden />
          </Button>
        )}
        <PlaceLink to="/help">All help</PlaceLink>
      </div>
    </div>
  );
}
