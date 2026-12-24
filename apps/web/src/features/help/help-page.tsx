import { useId, useState } from "react";

import { useRefusal } from "@/api/roles";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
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
    <>
      <div className="grid gap-3">
        <div className="grid max-w-sm gap-1.5">
          <Label htmlFor={id}>Search the help</Label>
          <Input
            id={id}
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <p role="status" className={found.length ? "sr-only" : "text-muted-foreground"}>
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
                  className="grid h-full content-start gap-1 rounded-lg border bg-card p-4 hover:bg-accent"
                >
                  <span className="font-medium">{title}</span>
                  <span className="text-muted-foreground">{lead}</span>
                </PlaceLink>
              </li>
            ))}
          </ul>
        )}
      </div>
      <section aria-labelledby={`${id}-keys`} className="grid gap-4 rounded-lg border bg-card p-4">
        <div>
          <h2 id={`${id}-keys`} className="font-medium">
            Keyboard shortcuts
          </h2>
          <p className="text-muted-foreground">
            In the workspace, press ? to see this list. No key places an order. The single keys can
            be turned off under Customize.
          </p>
        </div>
        <Shortcuts />
      </section>
    </>
  );
}

function TopicPage({ topic: { steps = [], good, open, role } }: { topic: Topic }) {
  const refusal = useRefusal(role ?? "viewer", "This");
  return (
    <div className="grid max-w-prose gap-6">
      {refusal && (
        <p role="note" className="rounded-lg border bg-card p-4">
          {refusal}
        </p>
      )}
      <ol className="grid list-decimal gap-2 pl-6 marker:text-muted-foreground">
        {steps.map((step) => (
          <li key={step} className="pl-1">
            {step}
          </li>
        ))}
      </ol>
      <section aria-label="Good to know" className="grid gap-2">
        <h2 className="font-medium">Good to know</h2>
        <ul className="grid list-disc gap-1 pl-6 marker:text-muted-foreground">
          {good.map((fact) => (
            <li key={fact} className="pl-1">
              {fact}
            </li>
          ))}
        </ul>
      </section>
      <div className="flex flex-wrap items-center gap-4">
        {open && !refusal && <Button onClick={() => navigate(open.to)}>{open.title}</Button>}
        <PlaceLink to="/help">All help</PlaceLink>
      </div>
    </div>
  );
}
