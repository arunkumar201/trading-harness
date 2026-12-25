/** Header, phone menu, the bar at the bottom of a phone and the footer. */
import type { ReactNode } from "react";

import { BottomBar } from "./bottom-bar";
import { Footer } from "./footer";
import { Header } from "./header";

export { Logo } from "./logo";

export function SiteShell({ path, children }: { path: string; children: ReactNode }) {
  return (
    // The scroll margins keep a focused link clear of the header and the phone's bottom bar.
    <div className="min-h-dvh overflow-x-clip bg-background text-base leading-relaxed text-foreground [&_:focus-visible]:scroll-mt-20 max-md:[&_:focus-visible]:scroll-mb-24 [&_[id]]:scroll-mt-20">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <Header path={path} />
      <main id="content">{children}</main>
      <Footer />
      <BottomBar path={path} />
    </div>
  );
}
