import { useEffect } from "react";

import { useInstruments } from "@/api/queries";
import { AlertWatcher } from "@/features/alerts";

import { CommandPalette } from "./command-palette";
import { DesktopLayout } from "./desktop-layout";
import { LayoutsDialog } from "./layouts/layouts-dialog";
import { NarrowLayout } from "./narrow-layout";
import { TopBar } from "./top-bar";
import { followOtherTabs, usePreferences } from "./preferences";
import { useMediaQuery } from "./use-media-query";

export function Workspace({ onSignedOut }: { onSignedOut: () => void }) {
  const wide = useMediaQuery("(min-width: 1024px)");
  const { data } = useInstruments();
  const fitToMarket = usePreferences((state) => state.fitToMarket);
  useEffect(() => {
    if (data) fitToMarket(data.instruments.map(({ symbol }) => symbol));
  }, [data, fitToMarket]);
  useEffect(followOtherTabs, []);
  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <TopBar />
      <main className="min-h-0 flex-1">{wide ? <DesktopLayout /> : <NarrowLayout />}</main>
      <CommandPalette onSignedOut={onSignedOut} />
      <LayoutsDialog />
      <AlertWatcher />
    </div>
  );
}
