import { PlaceLink } from "@/components/place-link";
import { LegalPage } from "@/features/legal/legal-page";
import { LEGAL } from "@/features/legal/texts";
import { cn } from "@/lib/utils";

import { PageHero, WRAP } from "../kit";
import { NotFoundPage } from "./not-found-page";

/** A notice with the public header and footer, for someone who isn't signed in. */
export function LegalSitePage({ id }: { id: string }) {
  const notice = LEGAL.find((one) => one.id === id);
  if (!notice) return <NotFoundPage />;
  return (
    <>
      <PageHero title={notice.title} lead={notice.lead} />
      <div className={cn(WRAP, "grid gap-10 py-12 lg:grid-cols-[14rem_minmax(0,1fr)]")}>
        <nav aria-label="Notices" className="lg:sticky lg:top-24 lg:self-start">
          <ul className="flex flex-wrap gap-2 lg:grid">
            {LEGAL.map((one) => (
              <li key={one.id}>
                <PlaceLink
                  to={`/legal/${one.id}`}
                  plain
                  aria-current={one.id === id ? "page" : undefined}
                  className="flex min-h-11 items-center rounded-lg border border-border px-3 text-sm text-muted-foreground aria-[current=page]:bg-accent aria-[current=page]:text-foreground"
                >
                  {one.title}
                </PlaceLink>
              </li>
            ))}
          </ul>
        </nav>
        <LegalPage notice={notice} />
      </div>
    </>
  );
}
