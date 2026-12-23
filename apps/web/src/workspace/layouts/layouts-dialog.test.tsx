import { act, screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { beforeEach, expect, it, vi } from "vitest";

import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";

import { closePalette } from "../palette-store";
import { usePreferences } from "../preferences";
import { Workspace } from "../workspace";
import { readLayout } from "./layout";
import { closeLayouts, useLayouts } from "./store";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  useLayouts.setState({ saved: [] });
  closePalette();
  closeLayouts();
});

function open() {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  return renderPanel(
    <>
      <Workspace onSignedOut={() => {}} />
      <Toaster />
    </>,
    createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
  );
}
type User = ReturnType<typeof open>["user"];

const run = (user: User, action: string) => user.keyboard(`{Control>}k{/Control}${action}{Enter}`);
const dialog = () => screen.findByRole("dialog", { name: "Layouts" });
const layout = (extra: object = {}) =>
  readLayout({ version: 1, name: "Evening", panels: ["screener", "news"], ...extra });

it("saves the screen under a name and opens it again, without a mouse", async () => {
  const { user } = open();
  await run(user, "Open Orders");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Orders" })).toHaveFocus());
  await run(user, "Save or manage layouts");
  await waitFor(() =>
    expect(screen.getByRole("textbox", { name: "Save this layout as" })).toHaveFocus(),
  );
  await user.keyboard("Morning{Enter}");
  expect(within(await dialog()).getByText("Saved Morning.")).toBeVisible();
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Orders" })).toHaveFocus());

  await run(user, "Open News");
  await waitFor(() => expect(screen.getByRole("tab", { name: "News" })).toHaveFocus());
  await run(user, "Open the layout Morning");
  expect(screen.getByRole("tab", { name: "Orders" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("Opened the layout Morning.")).toBeVisible();
}, 30_000);

it("says which panel a layout has that this version doesn't", async () => {
  useLayouts.getState().save(layout({ panels: ["heatmap", "news"] }));
  const { user } = open();
  await user.click(screen.getByRole("button", { name: "Layouts" }));
  await user.click(within(await dialog()).getByRole("button", { name: "Open Evening" }));
  expect(await screen.findByText(/This version of the app doesn't have: heatmap\./)).toBeVisible();
  expect(screen.getByRole("tab", { name: "News" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("downloads a layout that another computer can add", async () => {
  let blob: Blob | undefined;
  const createObjectURL = vi.fn((made: Blob) => {
    blob = made;
    return "blob:layout";
  });
  Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  useLayouts.getState().save(layout());
  const { user } = open();
  await user.click(screen.getByRole("button", { name: "Layouts" }));
  await user.click(within(await dialog()).getByRole("button", { name: "Download Evening" }));
  expect(click).toHaveBeenCalledOnce();
  const text = (await blob?.text()) ?? "";

  // The other computer has nothing saved.
  act(() => useLayouts.setState({ saved: [] }));
  const input = screen.getByLabelText("Add a layout from a file");
  await user.upload(input, new File([text], "layout.json", { type: "application/json" }));
  expect(await screen.findByText("Added Evening.")).toBeVisible();
  expect(useLayouts.getState().saved).toEqual([layout()]);
  await user.upload(input, new File([text], "layout.json", { type: "application/json" }));
  expect(await screen.findByText(/a layout named Evening already/)).toBeVisible();
  await user.upload(input, new File(["{"], "notes.json", { type: "application/json" }));
  expect(await screen.findByText("This is not a saved layout.")).toBeVisible();
  expect(useLayouts.getState().saved).toHaveLength(1);
});
