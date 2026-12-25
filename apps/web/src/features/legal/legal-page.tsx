import { FilePenLineIcon } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

import type { Notice } from "./texts";

/** Every notice is a draft until a lawyer has read it, and says so before anything else. */
export function LegalPage({ notice }: { notice: Notice }) {
  return (
    <article className="grid max-w-prose gap-6">
      <Alert role="note" variant="sample" className="border-dashed">
        <FilePenLineIcon aria-hidden />
        <AlertTitle>Draft, needs legal review</AlertTitle>
        <AlertDescription>
          No lawyer has read this text. It says how the app works today and promises nothing. The
          parts in [square brackets] are missing.
        </AlertDescription>
      </Alert>
      {notice.sections.map(({ title, text = [], items = [] }) => (
        <section
          key={title}
          aria-label={title}
          className="grid gap-2.5 border-b border-border pb-5 last:border-b-0 last:pb-0"
        >
          <h2 className="text-base font-semibold tracking-tight text-foreground">{title}</h2>
          {text.map((paragraph) => (
            <p key={paragraph} className="leading-relaxed text-foreground/90">
              {paragraph}
            </p>
          ))}
          {items.length > 0 && (
            <ul className="grid list-disc gap-1.5 pl-5 leading-relaxed text-foreground/90 marker:text-muted-foreground">
              {items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </article>
  );
}
