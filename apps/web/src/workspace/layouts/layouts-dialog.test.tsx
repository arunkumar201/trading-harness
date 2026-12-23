import { screen, waitFor, within } from "@testing-library/react";
import { Toaster } from "sonner";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { readLayout } from "@/api/layout";
import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";

import { closePalette } from "../palette-store";
import { usePreferences } from "../preferences";
import { Workspace } from "../workspace";
import { closeLayouts } from "./dialog-store";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  closePalette();
  closeLayouts();
});

function open(extra: Partial<HarnessApi> = {}) {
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
  const view = renderPanel(
    <>
      <Workspace onSignedOut={() => {}} />
      <Toaster />
    </>,
    { ...api, ...extra },
  );
  return { ...view, api };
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
  expect(await within(await dialog()).findByText("Saved Morning.")).toBeVisible();
  await user.keyboard("{Escape}");
  await waitFor(() => expect(screen.getByRole("tab", { name: "Orders" })).toHaveFocus());

  await run(user, "Open News");
  await waitFor(() => expect(screen.getByRole("tab", { name: "News" })).toHaveFocus());
  await run(user, "Open the layout Morning");
  expect(screen.getByRole("tab", { name: "Orders" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByText("Opened the layout Morning.")).toBeVisible();
}, 30_000);

it("says which panel a layout has that this version doesn't", async () => {
  const { user, api } = open();
  await api.saveLayout(layout({ panels: ["heatmap", "news"] }));
  await user.click(screen.getByRole("button", { name: "Layouts" }));
  await user.click(await within(await dialog()).findByRole("button", { name: "Open Evening" }));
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
  const { user, api } = open();
  await api.saveLayout(layout());
  await user.click(screen.getByRole("button", { name: "Layouts" }));
  await user.click(await within(await dialog()).findByRole("button", { name: "Download Evening" }));
  expect(click).toHaveBeenCalledOnce();
  const text = (await blob?.text()) ?? "";

  // The other computer has nothing saved.
  await user.click(screen.getByRole("button", { name: "Delete Evening" }));
  expect(await screen.findByText("No layouts are saved yet.")).toBeVisible();
  const input = screen.getByLabelText("Add a layout from a file");
  await user.upload(input, new File([text], "layout.json", { type: "application/json" }));
  expect(await screen.findByText("Added Evening.")).toBeVisible();
  expect(await api.listLayouts()).toEqual([layout()]);
  await screen.findByRole("button", { name: "Open Evening" });
  await user.upload(input, new File([text], "layout.json", { type: "application/json" }));
  expect(await screen.findByText(/a layout named Evening already/)).toBeVisible();
  await user.upload(input, new File(["{"], "notes.json", { type: "application/json" }));
  expect(await screen.findByText("This is not a saved layout.")).toBeVisible();
  expect(await api.listLayouts()).toHaveLength(1);
});

const refuse = () => Promise.reject(new ApiError("forbidden", "Your login can't do this.", 403));

it("says why the backend didn't save, load or delete, and keeps the name that was typed", async () => {
  const { user } = open({
    saveLayout: refuse,
    listLayouts: async () => [layout()],
    deleteLayout: refuse,
  });
  await user.click(screen.getByRole("button", { name: "Layouts" }));
  const name = screen.getByRole("textbox", { name: "Save this layout as" });
  await user.type(name, "Morning{Enter}");
  expect(await screen.findByText("Your login can't do this.")).toBeVisible();
  expect(name).toHaveValue("Morning");
  await user.click(await screen.findByRole("button", { name: "Delete Evening" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Your login can't do this.");
  expect(screen.getByRole("button", { name: "Open Evening" })).toBeVisible();
});
