import { act, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, expect, it } from "vitest";

import type { HarnessApi, QuoteStreamHandlers } from "@/api/client";
import { AlertsPanel } from "@/features/alerts";
import { OrderTicketPanel, PositionsPanel } from "@/features/trading";
import { makePosition } from "@/features/trading/test-data";
import { makeAccount, makeQuote, renderPanel, SAMPLE_META } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

beforeEach(() => usePreferences.setState({ symbol: "RELIANCE" }));

/** A backend, not the built-in sample one, that streams a price for each stock on screen. */
async function show(panel: ReactNode, synthetic: boolean) {
  let feed: QuoteStreamHandlers | undefined;
  const api: Partial<HarnessApi> = {
    kind: "api",
    getServices: async () => ({
      services: [],
      chat: { mode: "commands", model: null },
      live_trading: false,
    }),
    // Not a sample itself: the strip over every view then marks no prices, so each panel has to.
    getAccount: async () => makeAccount({ positions: [makePosition()], synthetic: false }),
    streamQuotes: (_, handlers) => {
      feed = handlers;
      return () => {};
    },
  };
  renderPanel(panel, api);
  await waitFor(() => expect(feed).toBeDefined());
  act(() =>
    feed?.onQuotes({ quotes: [makeQuote("RELIANCE", 100)], meta: { ...SAMPLE_META, synthetic } }),
  );
}

it.each([
  ["order ticket", <OrderTicketPanel key="t" />],
  ["positions", <PositionsPanel key="p" />],
  ["alerts", <AlertsPanel key="a" />],
])("marks made-up prices from the API in the %s, and only those", async (_, panel) => {
  await show(panel, true);
  expect(screen.getByText("Sample prices")).toBeVisible();
});

it("says nothing about real prices", async () => {
  await show(<OrderTicketPanel />, false);
  expect(screen.queryByText("Sample prices")).toBeNull();
});
