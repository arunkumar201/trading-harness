import { CheckIcon, FlaskConicalIcon, ShieldCheckIcon } from "lucide-react";

import { PlaceLink } from "@/components/place-link";
import { cn } from "@/lib/utils";

import { REPOSITORY_URL } from "../catalog";
import { WRAP } from "../kit";
import { COLUMNS } from "./links";
import { Logo } from "./logo";

const LIVE_NOTES = [
  {
    icon: CheckIcon,
    title: "Works today.",
    text: "Paper trading, daily leads, stock timelines, risk limits, research, backtests and alerts.",
  },
  {
    icon: FlaskConicalIcon,
    title: "Sample data.",
    text: "Prices and news are made up until a real source is connected.",
  },
  {
    icon: ShieldCheckIcon,
    title: "No real orders.",
    text: "Nothing here can reach a broker or an exchange.",
  },
];

const YEAR = new Date().getFullYear();

export function Footer() {
  return (
    <footer className="border-t border-border bg-card pb-[calc(5rem+env(safe-area-inset-bottom))] md:pb-6">
      <div className={cn(WRAP, "grid gap-10 pt-14")}>
        <div className="grid gap-10 lg:grid-cols-[1fr_3fr]">
          <div className="grid content-start gap-3 justify-self-start">
            <Logo />
            <p className="max-w-[32ch] text-sm text-muted-foreground">
              Research and paper trading for shares on NSE and BSE.
            </p>
          </div>
          <div className="grid grid-cols-2 gap-8 sm:grid-cols-3 lg:grid-cols-5">
            {COLUMNS.map(({ title, links }) => (
              <nav key={title} aria-label={title} className="grid content-start md:gap-1">
                <h2 className="pb-2 text-sm font-semibold">{title}</h2>
                {links.map((link) => (
                  <PlaceLink
                    key={link.to}
                    to={link.to}
                    plain
                    className="flex min-h-11 items-center text-sm text-muted-foreground transition-colors hover:text-foreground md:min-h-8"
                  >
                    {link.title}
                  </PlaceLink>
                ))}
              </nav>
            ))}
          </div>
        </div>
        <div className="grid gap-5 border-y border-border py-8">
          <h2 className="text-sm font-semibold">What works today</h2>
          <ul className="grid gap-5 md:grid-cols-3 md:gap-8">
            {LIVE_NOTES.map(({ icon: Icon, title, text }) => (
              <li key={title} className="flex gap-3 text-sm text-muted-foreground">
                <span className="grid size-8 shrink-0 place-items-center rounded-full border border-border">
                  <Icon aria-hidden className="size-4 text-primary" />
                </span>
                <p>
                  <strong className="font-semibold text-foreground">{title}</strong> {text}
                </p>
              </li>
            ))}
          </ul>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 text-sm text-muted-foreground">
          <p>© {YEAR} Trading harness. Information, not investment advice.</p>
          <a
            href={REPOSITORY_URL}
            target="_blank"
            rel="noreferrer"
            className="flex min-h-11 items-center underline underline-offset-4 hover:text-foreground"
          >
            Source code on GitHub
          </a>
        </div>
        {/* Sized so that the name fills the width and never runs past it. */}
        <p
          aria-hidden
          className="site-wordmark text-center text-[13.8vw] leading-none font-semibold tracking-[-0.05em] whitespace-nowrap select-none xl:text-[11.4rem]"
        >
          Trading harness
        </p>
      </div>
    </footer>
  );
}
