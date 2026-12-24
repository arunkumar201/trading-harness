import { LAYOUT_VERSION } from "@/api/layout";
import type { Layout } from "@/api/types";

import { PINNED_TABS } from "../preferences";
import { DEFAULT_ARRANGEMENT, type Arrangement } from "../sections";

const NO_CHANGE: Layout["chart"] = { timeframe: null, style: null, indicators: {} };

const preset = (
  name: string,
  panels: string[],
  sections: Arrangement,
  sizes: Layout["sizes"],
): Layout => ({
  version: LAYOUT_VERSION,
  name,
  panels,
  sizes,
  chart: NO_CHANGE,
  sections: { ...sections, dock: [...PINNED_TABS] },
});

/** Layouts to start from. They are part of the app, so nobody can delete or replace one. */
export const PRESETS: readonly { layout: Layout; what: string }[] = [
  {
    what: "The market, one stock and the ticket",
    layout: preset("Trade", ["watchlist", "positions", "predictions"], DEFAULT_ARRANGEMENT, {
      columns: { left: 19, centre: 57, right: 24 },
      left: { markets: 56, movers: 44 },
      centre: { chart: 62, dock: 38 },
      right: { trade: 58, ai: 42 },
    }),
  },
  {
    what: "More room for reports, news and the AI view",
    layout: preset(
      "Research",
      ["watchlist", "research", "predictions"],
      { top: ["strip"], left: ["markets"], centre: ["chart", "dock"], right: ["ai"] },
      { columns: { left: 18, centre: 54, right: 28 }, centre: { chart: 40, dock: 60 } },
    ),
  },
  {
    what: "How the paper account did",
    layout: preset(
      "Review",
      ["performance", "chat"],
      { top: ["strip"], left: [], centre: ["dock", "chart"], right: ["ai"] },
      { columns: { centre: 70, right: 30 }, centre: { dock: 60, chart: 40 } },
    ),
  },
  {
    what: "The chart and nothing beside it",
    layout: preset("Chart only", [], { top: [], left: [], centre: ["chart"], right: [] }, {}),
  },
];
