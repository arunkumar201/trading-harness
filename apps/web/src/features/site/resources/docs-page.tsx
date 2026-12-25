import { PlaceLink } from "@/components/place-link";
import { cn } from "@/lib/utils";

import { FEATURES } from "../catalog";
import { CtaBand, PageHero, StatusTag, WRAP } from "../kit";
import { DOCS, type DocSection } from "./docs";

const TOC = [
  ...DOCS.map(({ id, title }) => ({ id, title })),
  { id: "features", title: "Features" },
];

function Part({ id, title, text = [], steps, code, after = [] }: DocSection) {
  return (
    <section aria-labelledby={id} className="grid min-w-0 gap-3">
      <h2 id={id} className="scroll-mt-24 text-2xl font-semibold tracking-tight">
        {title}
      </h2>
      {text.map((paragraph) => (
        <p key={paragraph} className="break-words">
          {paragraph}
        </p>
      ))}
      {steps && (
        <ol className="grid list-decimal gap-1.5 pl-5 marker:text-muted-foreground">
          {steps.map((step) => (
            <li key={step} className="break-words">
              {step}
            </li>
          ))}
        </ol>
      )}
      {code && (
        <pre className="rounded-xl border border-border bg-card p-4 text-xs break-words whitespace-pre-wrap sm:text-sm">
          <code className="num">{code}</code>
        </pre>
      )}
      {after.map((paragraph) => (
        <p key={paragraph} className="break-words text-muted-foreground">
          {paragraph}
        </p>
      ))}
    </section>
  );
}

export function DocsPage() {
  return (
    <>
      <PageHero
        title="Get started"
        lead="Run the app, sign in and place a practice order. It works with no keys, on sample data."
      />
      <div className={cn(WRAP, "grid gap-10 py-12 lg:grid-cols-[14rem_minmax(0,1fr)]")}>
        <nav aria-label="On this page" className="lg:sticky lg:top-24 lg:self-start">
          <ul className="flex flex-wrap gap-2 text-sm lg:grid lg:gap-1">
            {TOC.map(({ id, title }) => (
              <li key={id}>
                <a
                  href={`#${id}`}
                  className="flex min-h-11 items-center rounded-lg border border-border px-3 text-muted-foreground hover:text-foreground lg:min-h-8 lg:border-0 lg:px-0"
                >
                  {title}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="grid max-w-3xl min-w-0 gap-12">
          {DOCS.map((section) => (
            <Part key={section.id} {...section} />
          ))}
          <section aria-labelledby="features" className="grid gap-3">
            <h2 id="features" className="scroll-mt-24 text-2xl font-semibold tracking-tight">
              Features
            </h2>
            <p>Once signed in, the Help page in the app has each task step by step.</p>
            <ul className="grid gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-2">
              {FEATURES.map(({ slug, title, blurb, status }) => (
                <li key={slug} className="grid content-start gap-1 bg-card p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <PlaceLink
                      to={`/features/${slug}`}
                      className="text-foreground decoration-primary dark:text-primary"
                    >
                      {title}
                    </PlaceLink>
                    <StatusTag status={status} />
                  </div>
                  <p className="text-sm text-muted-foreground">{blurb}</p>
                </li>
              ))}
              {FEATURES.length % 2 === 1 && <li aria-hidden className="hidden bg-card sm:block" />}
            </ul>
          </section>
        </div>
      </div>
      <CtaBand title="Ready to try it?" lead="Sign in, or see how to get an account." />
    </>
  );
}
