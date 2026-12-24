import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { useChartSettings } from "@/features/chart/settings";
import { useDrawings } from "@/features/chart/drawings/store";
import { renderPanel } from "@/test/render";

import { closePalette } from "./palette-store";
import { closeDialog } from "./dialogs";
import { closeLayouts } from "./layouts/dialog-store";
import { useIntents, usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));

const SLOW = { timeout: 10_000 };

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useIntents.setState({ ticket: null, drawTool: null });
  useDrawings.setState({ bySymbol: {} });
  useChartSettings.setState(useChartSettings.getInitialState(), true);
  closePalette();
  closeLayouts();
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
  const placeOrder = vi.fn(api.placeOrder);
  const confirmDraft = vi.fn(api.confirmDraft);
  const view = renderPanel(<Workspace onSignedOut={() => {}} />, {
    ...api,
    placeOrder,
    confirmDraft,
  });
  await screen.findByRole("form", { name: "Paper order" }, SLOW);
  await screen.findByTestId("chart-legend", {}, SLOW);
  await screen.findByRole("button", { name: /^RELIANCE NSE/ }, SLOW);
  const sent = () => placeOrder.mock.calls.length + confirmDraft.mock.calls.length;
  return { ...view, sent };
}

const letters = Array.from({ length: 26 }, (_, i) => String.fromCharCode(97 + i));
const digits = Array.from({ length: 10 }, (_, i) => String(i));
const KEYS = [...letters, ...digits, "+", "-", "/", "?", "{Enter}", " ", "{Delete}", "{F2}"];

it("sends no order with one press, whatever the key and wherever the keyboard is", async () => {
  const { user, sent } = await open();
  const places: (() => HTMLElement | null)[] = [
    // Nowhere, as after a press on an empty part of the page.
    () => null,
    () => screen.getByRole("application"),
    () => screen.getByRole("button", { name: /^RELIANCE NSE/ }),
    () => screen.getByRole("textbox", { name: "Quantity" }),
  ];
  for (const place of places) {
    for (const key of KEYS) {
      act(() => {
        // "/" and "?" open a window of their own.
        closePalette();
        closeDialog();
        usePreferences.setState({ symbol: "RELIANCE", watchlist: ["RELIANCE", "TCS"] });
        useIntents.setState({ ticket: null });
      });
      // Back from a review that the press before opened.
      if (screen.queryByRole("region", { name: "Review paper order" })) {
        await user.keyboard("{Escape}");
      }
      act(() => {
        (document.activeElement as HTMLElement | null)?.blur();
        place()?.focus();
      });
      await user.keyboard(key);
    }
  }
  expect(sent()).toBe(0);
}, 60_000);

const actions = () => within(screen.getByRole("group", { name: "Actions" }));

it("sends no order from any entry of the search box", async () => {
  const { user, sent } = await open();
  await user.keyboard("{Control>}k{/Control}");
  const count = actions().getAllByRole("option").length;
  expect(count).toBeGreaterThan(30);
  for (let index = 0; index < count; index++) {
    const entry = actions().getAllByRole("option")[index];
    if (entry) await user.click(entry);
    act(() => {
      closeLayouts();
      closeDialog();
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await user.keyboard("{Control>}k{/Control}");
  }
  expect(sent()).toBe(0);
}, 60_000);

it("trades from the keyboard in two presses: B fills the ticket, then review and send", async () => {
  const { user, sent } = await open();
  await user.keyboard("{Control>}k{/Control}Open Chart{Enter}");
  // The keyboard gets there a frame later. Until then it would be taken back from the ticket.
  await waitFor(() => expect(document.querySelector("[data-panel=chart]")).toHaveFocus());
  act(() => screen.getByRole("application").focus());
  await user.keyboard("b");
  await waitFor(() => expect(screen.getByRole("textbox", { name: "Quantity" })).toHaveFocus());
  await user.keyboard("{Enter}");
  expect(screen.getByRole("button", { name: "Buy 1 RELIANCE" })).toHaveFocus();
  expect(sent()).toBe(0);
  await user.keyboard("{Enter}");
  await waitFor(() => expect(sent()).toBe(1));
}, 30_000);

it("starts a drawing from the search box and gives the keyboard to the chart", async () => {
  const { user } = await open();
  await user.keyboard("{Control>}k{/Control}Draw a level{Enter}");
  await waitFor(() => expect(screen.getByRole("application")).toHaveFocus());
  await user.keyboard("{Enter}{Enter}");
  expect(useDrawings.getState().bySymbol["RELIANCE"]).toEqual([
    expect.objectContaining({ kind: "level" }),
  ]);
}, 30_000);

it("changes the watchlist and the chart from the search box, then goes back", async () => {
  const { user } = await open();
  const row = screen.getByRole("button", { name: /^RELIANCE NSE/ });
  act(() => row.focus());
  await user.keyboard("{Control>}k{/Control}Hide RSI{Enter}");
  expect(row).toHaveFocus();
  await user.keyboard("{Control>}k{/Control}");
  expect(screen.getByRole("option", { name: "Show RSI 14 on the chart" })).toBeVisible();
  await user.keyboard("{Escape}");
  expect(row).toHaveFocus();
  await user.keyboard("{Control>}k{/Control}Remove RELIANCE from{Enter}");
  expect(usePreferences.getState().watchlist).not.toContain("RELIANCE");
  await user.keyboard("{Control>}k{/Control}Open Chat{Enter}");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Chat" })).toHaveFocus());
}, 30_000);
