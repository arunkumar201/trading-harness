import { type ReactNode, useEffect } from "react";

import { AboutPage, ContactPage, PricingPage, SecurityPage } from "./company";
import { LandingPage } from "./landing";
import { FeaturePage, FeaturesPage, IntegrationsPage, SolutionPage } from "./product";
import {
  ChangelogPage,
  DocsPage,
  LegalSitePage,
  NotFoundPage,
  PublicStatusPage,
  SignUpPage,
} from "./resources";
import { SiteShell } from "./shell";

const PAGES: Record<string, [title: string, page: () => ReactNode]> = {
  "/": ["Research and paper trading for NSE and BSE", LandingPage],
  "/welcome": ["Research and paper trading for NSE and BSE", LandingPage],
  "/features": ["Features", FeaturesPage],
  "/integrations": ["Integrations", IntegrationsPage],
  "/pricing": ["Pricing", PricingPage],
  "/security": ["Security", SecurityPage],
  "/about": ["About", AboutPage],
  "/contact": ["Contact", ContactPage],
  "/docs": ["Docs", DocsPage],
  "/changelog": ["Changelog", ChangelogPage],
  "/status": ["Status", PublicStatusPage],
  "/signup": ["Get access", SignUpPage],
};

function pageAt(path: string): [title: string, page: ReactNode] {
  const [, group, id = ""] = /^\/(features|solutions|legal)\/([a-z0-9-]+)$/.exec(path) ?? [];
  if (group === "features") return ["Features", <FeaturePage key={id} slug={id} />];
  if (group === "solutions") return ["Solutions", <SolutionPage key={id} slug={id} />];
  if (group === "legal") return ["Legal", <LegalSitePage key={id} id={id} />];
  const found = PAGES[path];
  if (!found) return ["Page not found", <NotFoundPage key={path} />];
  const [title, Page] = found;
  return [title, <Page key={title} />];
}

/** The public pages, all inside one header and footer. */
export function Site({ path }: { path: string }) {
  const [title, page] = pageAt(path);
  useEffect(() => {
    // Every page starts at its top.
    if (path) window.scrollTo(0, 0);
  }, [path]);
  useEffect(() => {
    const before = document.title;
    document.title = `${title} · Trading harness`;
    return () => {
      document.title = before;
    };
  }, [title]);
  return <SiteShell path={path}>{page}</SiteShell>;
}
