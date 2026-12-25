import { KeyRoundIcon, type LucideIcon, ServerIcon, TicketPlusIcon } from "lucide-react";

import { useSession } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Button } from "@/components/ui/button";
import { JOIN_PATH } from "@/lib/route";
import { cn } from "@/lib/utils";

import { useSiteCta, PageHero, WRAP } from "../kit";
import type { Action } from "../kit";

interface Way {
  icon: LucideIcon;
  title: string;
  text: string;
  to: Action;
}

/** There is no open sign-up: an account comes from an admin, or is the first one on a new server. */
export function SignUpPage() {
  const setupOpen = useSession().data?.setup === "open";
  const { primary, signedIn } = useSiteCta();
  const ways: Way[] = [
    {
      icon: TicketPlusIcon,
      title: "You were invited",
      text: "An admin of your workspace sends you a link. Open it and choose your password.",
      to: { label: "Join with invitation", to: JOIN_PATH },
    },
    {
      icon: ServerIcon,
      title: "You run your own copy",
      text: setupOpen
        ? "This server has no account yet. Make the first admin now."
        : "The first admin is made on the server itself. The docs show how.",
      to: setupOpen
        ? { label: "Create the first admin", to: "/setup" }
        : { label: "Read the docs", to: "/docs" },
    },
    {
      icon: KeyRoundIcon,
      title: "You have an account",
      text: signedIn
        ? "You are in already."
        : "Sign in with the name and password of your account.",
      to: setupOpen ? { label: "Get started", to: "/docs" } : primary,
    },
  ];
  return (
    <>
      <PageHero
        title="Get access"
        lead="Open sign-up is not available yet. Accounts are given out inside a workspace."
      />
      <ul className={cn(WRAP, "grid gap-5 py-12 md:grid-cols-3")}>
        {ways.map(({ icon: Icon, title, text, to }) => (
          <li
            key={title}
            className="grid content-start gap-3 rounded-2xl border border-border bg-card p-6"
          >
            <Icon aria-hidden className="size-6 text-primary" strokeWidth={1.75} />
            <h2 className="text-lg font-semibold">{title}</h2>
            <p className="text-muted-foreground">{text}</p>
            <Button asChild variant="outline" className="h-11 justify-self-start">
              <PlaceLink to={to.to} plain>
                {to.label}
              </PlaceLink>
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}
