import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { readLayout } from "@/api/layout";
import { createSampleApi } from "@/api/sample";
import type { IntegrationSummary } from "@/api/types";
import { INTEGRATION_PANELS } from "@/features/integrations/panels";
import { renderPanel, signedInAs } from "@/test/render";

import { closeDialog, openDialog } from "./dialogs";
import { applyLayout, currentLayout } from "./layouts/layout";
import { closePalette } from "./palette-store";
import { usePreferences } from "./preferences";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

const summary = (id: string, title: string, on: boolean): IntegrationSummary => ({
  id,
  title,
  on,
  state: on ? "live" : "off",
});
const integrations = [
  summary("openbb", "OpenBB macro data", true),
  summary("worldmonitor", "WorldMonitor", false),
];
const series = {
  series: [],
  meta: {
    source: "FRED",
    notice: "Not endorsed.",
    terms_url: "https://fred.stlouisfed.org",
    synthetic: false,
  },
};

function open(search = "", isWide = true) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: isWide && query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  window.history.replaceState(null, "", `/${search}`);
  return renderPanel(<Workspace onSignedOut={() => {}} />, {
    ...createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }),
    ...signedInAs("viewer"),
    getIntegrations: async () => integrations,
    getMacroSeries: async () => series,
  });
}
const params = () => new URLSearchParams(window.location.search);
const dock = () => screen.getByRole("tablist", { name: "Account and research" });
const tabs = () =>
  within(dock())
    .getAllByRole("tab")
    .map((tab) => tab.textContent);

beforeEach(() => {
  usePreferences.setState(usePreferences.getInitialState(), true);
  closePalette();
  closeDialog();
});

it("has a tab for each integration with a screen, under More until it is pinned", async () => {
  const { user } = open();
  // jsdom has no layout, so a press here would land on the handle that resizes.
  (await screen.findByRole("button", { name: "More" })).focus();
  await user.keyboard("{Enter}");
  for (const { title } of INTEGRATION_PANELS) {
    expect(await screen.findByRole("menuitem", { name: new RegExp(`^${title}`) })).toBeVisible();
  }
  expect(await screen.findByRole("menuitem", { name: "World markets (off)" })).toBeVisible();
  await user.click(screen.getByRole("menuitem", { name: "Macro" }));
  expect(await screen.findByRole("region", { name: "Macro series" })).toBeVisible();
  await waitFor(() => expect(params().get("dock")).toBe("integration_openbb"));
});

it("opens from a link, and says there that its integration is off", async () => {
  open("?dock=integration_worldmonitor");
  expect(await screen.findByText("WorldMonitor is off")).toBeVisible();
  expect(screen.getByRole("tab", { name: "World markets" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  expect(params().get("dock")).toBe("integration_worldmonitor");
});

it("ignores a link to an integration that this version lacks", async () => {
  open("?dock=integration_moon");
  expect(await screen.findByRole("tab", { name: "Positions" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await waitFor(() => expect(params().get("dock")).toBe("positions"));
});

it("is pinned, moved and hidden like any other tab, and a layout keeps that", async () => {
  const { user } = open();
  await screen.findByRole("tab", { name: "Positions" });
  act(() => openDialog("customize"));
  const list = within(await screen.findByRole("list", { name: "Tabs under the chart" }));
  await user.click(list.getByRole("switch", { name: "Show Macro as a tab" }));
  await user.click(list.getByRole("button", { name: "Move Macro up" }));
  const pinned = [
    "Positions",
    "Orders",
    "Leads",
    "News",
    "Research",
    "Backtests",
    "Macro",
    "Alerts",
  ];
  act(() => closeDialog());
  await waitFor(() => expect(tabs()).toEqual(pinned));
  act(() => screen.getByRole("tab", { name: "Macro" }).focus());
  // As the backend keeps it: through JSON, and read with care.
  const saved = readLayout(JSON.parse(JSON.stringify(currentLayout("Macro desk"))));

  act(() => usePreferences.setState(usePreferences.getInitialState(), true));
  expect(tabs()).not.toContain("Macro");
  act(() => expect(applyLayout(saved)).toEqual([]));
  expect(tabs()).toEqual(pinned);
  expect(screen.getByRole("tab", { name: "Macro" })).toHaveAttribute("aria-selected", "true");

  act(() => openDialog("customize"));
  await user.click(await screen.findByRole("switch", { name: "Show Macro as a tab" }));
  expect(usePreferences.getState().dockPinned).not.toContain("integration_openbb");
});

it("opens from the search box and on a phone", async () => {
  const { user } = open("", false);
  await screen.findByRole("navigation", { name: "Places" });
  await user.keyboard("{Control>}k{/Control}");
  await user.keyboard("Open Macro{Enter}");
  expect(await screen.findByRole("region", { name: "Macro series" })).toBeVisible();
  await waitFor(() => expect(params().get("panel")).toBe("integration_openbb"));
  expect(
    within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", {
      name: /More/,
    }),
  ).toHaveAttribute("aria-current", "page");
});
