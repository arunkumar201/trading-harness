import { act, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { makeQuote, renderPanel } from "@/test/render";

import { usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const wide = (matches: boolean) =>
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: matches && query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );

const sample = () => createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("finds a stock from the keyboard", async () => {
  wide(true);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await user.keyboard("{Control>}k{/Control}");
  const palette = await screen.findByRole("dialog", { name: "Search or run" });
  await within(palette).findByRole("option", { name: /TCS/ });
  await user.keyboard("Tata Consultancy{Enter}");
  expect(usePreferences.getState().symbol).toBe("TCS");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("shows one panel at a time on a phone and follows a Buy press to the ticket", async () => {
  wide(false);
  const { user } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  expect(screen.getByRole("tab", { name: "Chart" })).toHaveAttribute("aria-selected", "true");
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("Buy RELIANCE{Enter}");
  expect(screen.getByRole("tab", { name: "Trade" })).toHaveAttribute("aria-selected", "true");
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("Open News{Enter}");
  expect(screen.getByRole("tab", { name: "News" })).toHaveAttribute("aria-selected", "true");
});

it("draws a price change in a small part of the page, not the whole workspace", async () => {
  wide(true);
  const { tick } = renderPanel(<Workspace onSignedOut={() => {}} />, sample());
  await screen.findByRole("row", { name: /HDFCBANK/ });
  await act(async () => {});
  const drawn = new Set<Node>();
  const observer = new MutationObserver((records) => {
    for (const record of records) drawn.add(record.target);
  });
  observer.observe(document.body, { subtree: true, childList: true, characterData: true });
  tick(makeQuote("ITC", 101, { time: Date.now() + 60_000 }));
  for (const record of observer.takeRecords()) drawn.add(record.target);
  observer.disconnect();
  expect(drawn.size).toBeGreaterThan(0);
  expect(drawn.size).toBeLessThan(15);
});
