import { FilePenLineIcon } from "lucide-react";

import type { Notice } from "./texts";

/** Every notice is a draft until a lawyer has read it, and says so before anything else. */
export function LegalPage({ notice }: { notice: Notice }) {
  return (
    <article className="grid max-w-prose gap-6">
      <div
        role="note"
        className="flex gap-3 rounded-lg border-2 border-dashed border-sample bg-sample-fill p-4 text-sample"
      >
        <FilePenLineIcon aria-hidden className="mt-0.5 size-5 shrink-0" />
        <div>
          <p className="font-semibold">Draft, needs legal review</p>
          <p>
            No lawyer has read this text. It says how the app works today and promises nothing. The
            parts in [square brackets] are missing.
          </p>
        </div>
      </div>
      {notice.sections.map(({ title, text = [], items = [] }) => (
        <section key={title} aria-label={title} className="grid gap-2">
          <h2 className="text-base font-semibold">{title}</h2>
          {text.map((paragraph) => (
            <p key={paragraph}>{paragraph}</p>
          ))}
          {items.length > 0 && (
            <ul className="grid list-disc gap-1 pl-5">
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
