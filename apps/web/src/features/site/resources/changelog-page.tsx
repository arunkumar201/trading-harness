import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

import { REPOSITORY_URL } from "../catalog";
import { PageHero, WRAP } from "../kit";
import { CHANGES } from "./changelog";

export function ChangelogPage() {
  return (
    <>
      <PageHero title="Changelog" lead="What has been added to the app, newest first." />
      <div className={cn(WRAP, "grid gap-10 py-12")}>
        <ol className="grid gap-10">
          {CHANGES.map(({ date, title, items }) => (
            <li
              key={date}
              className="grid gap-3 border-b border-border pb-10 last:border-b-0 md:grid-cols-[12rem_minmax(0,1fr)]"
            >
              <time dateTime={date} className="text-muted-foreground">
                {formatDate(date)}
              </time>
              <div className="grid max-w-3xl gap-3">
                <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
                <ul className="grid list-disc gap-1.5 pl-5 marker:text-muted-foreground">
                  {items.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              </div>
            </li>
          ))}
        </ol>
        <p className="text-sm text-muted-foreground">
          The full history is in the{" "}
          <a
            href={`${REPOSITORY_URL}/commits/main`}
            target="_blank"
            rel="noreferrer"
            className="underline underline-offset-4 hover:text-foreground"
          >
            commit log on GitHub
          </a>
          .
        </p>
      </div>
    </>
  );
}
