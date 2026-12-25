import {
  ArrowRightIcon,
  KeyRoundIcon,
  OctagonXIcon,
  ScrollTextIcon,
  ShieldAlertIcon,
  SparklesIcon,
  UsersIcon,
} from "lucide-react";
import { useState } from "react";

import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { Section, Window } from "../kit";

const CONTROLS = [
  {
    icon: ShieldAlertIcon,
    title: "Risk limits in code",
    text: "Order value, position and sector size, daily loss and drawdown are checked before any order.",
  },
  {
    icon: SparklesIcon,
    title: "The assistant drafts, you send",
    text: "It can’t send an order or change a limit, a user or a setting.",
  },
  {
    icon: UsersIcon,
    title: "Three roles",
    text: "A viewer reads, a trader also trades on paper, an admin manages people and limits.",
  },
  {
    icon: KeyRoundIcon,
    title: "Two-step sign-in",
    text: "An authenticator app, recovery codes and a list of the browsers that are signed in.",
  },
  {
    icon: ScrollTextIcon,
    title: "Activity log",
    text: "Entries are tied together, so a check finds one that was changed or removed.",
  },
];

/** The stop button, as a picture that answers. */
function StopPreview() {
  const [stopped, setStopped] = useState(false);
  return (
    <Window title="Stop trading">
      <div className="grid gap-4 p-5">
        <div className="flex items-center justify-between gap-3">
          <span className="text-sm text-muted-foreground">Paper account</span>
          <Badge variant={stopped ? "down" : "up"}>{stopped ? "Stopped" : "Active"}</Badge>
        </div>
        <Button
          type="button"
          size="lg"
          variant={stopped ? "outline" : "destructive"}
          className="h-12"
          onClick={() => setStopped(!stopped)}
        >
          <OctagonXIcon aria-hidden />
          {stopped ? "Allow trading again" : "Stop trading"}
        </Button>
        <p role="status" className="min-h-10 text-sm">
          {stopped
            ? "Waiting orders are cancelled and new ones are refused, for everyone."
            : "One press stops the paper account for the whole workspace."}
        </p>
        <p className="text-xs text-muted-foreground">
          In the app only an admin, signed in recently, can allow trading again.
        </p>
      </div>
    </Window>
  );
}

export function Controls() {
  return (
    <Section
      id="controls"
      title="Controls that don’t depend on a model’s good sense."
      lead="What an assistant says can be wrong. What an order may do is decided by code."
      className="border-t border-border"
    >
      <div className="grid items-start gap-10 lg:grid-cols-[1.4fr_1fr]">
        <ul className="grid">
          {CONTROLS.map(({ icon: Icon, title, text }) => (
            <li
              key={title}
              className="flex gap-4 border-t border-border py-5 first:border-t-0 first:pt-0"
            >
              <Icon aria-hidden className="mt-1 size-5 shrink-0 text-primary" strokeWidth={1.75} />
              <div className="grid gap-1">
                <h3 className="font-semibold">{title}</h3>
                <p className="max-w-[60ch] text-muted-foreground">{text}</p>
              </div>
            </li>
          ))}
        </ul>
        <div className="grid gap-4">
          <StopPreview />
          <PlaceLink
            to="/security"
            plain
            className="inline-flex min-h-11 w-fit items-center gap-2 text-sm font-semibold underline-offset-4 hover:underline"
          >
            Read about security
            <ArrowRightIcon aria-hidden className="size-4" />
          </PlaceLink>
        </div>
      </div>
    </Section>
  );
}
