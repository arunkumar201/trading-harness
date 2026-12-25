import { act, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";

import { closeDialog } from "./dialogs";
import { closePalette } from "./palette-store";
import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState(useIntents.getInitialState(), true);
  closePalette();
  closeDialog();
});

async function open() {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const view = renderPanel(<Workspace onSignedOut={() => {}} />, api);
  await screen.findByRole("form", { name: "Paper order" });
  act(() => (document.activeElement as HTMLElement | null)?.blur());
  return view;
}

it("goes to a panel with Alt and a digit, and brings a hidden section back", async () => {
  const { user } = await open();
  await user.keyboard("{Alt>}6{/Alt}");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Chat" })).toHaveFocus());
  act(() => usePreferences.getState().arrange((now) => ({ ...now, right: ["ai"] })));
  expect(screen.queryByRole("region", { name: "Trade" })).toBeNull();
  await user.keyboard("{Alt>}4{/Alt}");
  await waitFor(() => expect(screen.getByRole("region", { name: "Trade" })).toHaveFocus());
});

it("fills the ticket with S, but not while someone types or single keys are off", async () => {
  const { user } = await open();
  // The ticket takes a request at once, so the store alone doesn't show that there was one.
  const asked: unknown[] = [];
  useIntents.subscribe(({ ticket }) => {
    if (ticket) asked.push(ticket);
  });
  // Not with a click: jsdom puts everything in one spot, where the panels take it for a drag of a divider.
  act(() => screen.getByRole("textbox", { name: "Quantity" }).focus());
  await user.keyboard("s");
  expect(asked).toEqual([]);
  act(() => (document.activeElement as HTMLElement | null)?.blur());
  act(() => usePreferences.getState().setSingleKeys(false));
  await user.keyboard("s?");
  expect(asked).toEqual([]);
  expect(screen.queryByRole("dialog")).toBeNull();
  act(() => usePreferences.getState().setSingleKeys(true));
  await user.keyboard("s");
  expect(asked).toEqual([expect.objectContaining({ symbol: "RELIANCE", side: "SELL" })]);
  expect(screen.getByRole("radio", { name: "Sell" })).toBeChecked();
});

it("lists the shortcuts with ?", async () => {
  const { user } = await open();
  await user.keyboard("?");
  expect(await screen.findByRole("dialog", { name: "Keyboard shortcuts" })).toHaveTextContent(
    "Stop paper trading at once",
  );
});

it("hides and moves sections from the Customize window", async () => {
  const { user } = await open();
  await user.click(screen.getByRole("button", { name: "Customize" }));
  await screen.findByRole("dialog", { name: "Customize" });
  await user.click(screen.getByRole("switch", { name: "Show Movers and sectors" }));
  expect(usePreferences.getState().sections.left).toEqual(["markets"]);
  await user.click(screen.getByRole("combobox", { name: "Column of Order ticket" }));
  await user.click(await screen.findByRole("option", { name: "Left" }));
  expect(usePreferences.getState().sections).toMatchObject({
    left: ["markets", "trade"],
    right: ["ai"],
  });
  await user.click(screen.getByRole("button", { name: "Move Order ticket up" }));
  expect(usePreferences.getState().sections.left).toEqual(["trade", "markets"]);
  await user.click(screen.getByRole("button", { name: "Back to the usual sections" }));
  expect(usePreferences.getState().sections.left).toEqual(["markets", "movers"]);
});
