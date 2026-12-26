import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import type { CompanySettings } from "@/api/types";
import { INDIA, useDisplay } from "@/lib/display";
import { formatDateTime } from "@/lib/format";
import { renderPanel } from "@/test/render";

import { closeDialog, useDialogs } from "./dialogs";
import { usePreferences } from "./preferences";
import { useDisplaySync } from "./use-display-sync";
import { Workspace } from "./workspace";

vi.mock("@/features/chart", () => ({ ChartPanel: () => <p>Chart</p> }));

beforeEach(() => {
  closeDialog();
  usePreferences.setState(usePreferences.getInitialState(), true);
  useDisplay.setState(INDIA);
});

const COMPANY: CompanySettings = {
  country: "US",
  home_market: "BSE",
  currency: "USD",
  time_zone: "America/New_York",
  currency_locked: null,
  markets: [],
};

function Time() {
  useDisplaySync(true);
  return <p>{formatDateTime("2026-12-22T10:00:00Z")}</p>;
}
const open = (settings: Partial<CompanySettings> = {}) => {
  const methods: Partial<HarnessApi> = {
    kind: "api",
    getCompanySettings: async () => ({ ...COMPANY, ...settings }),
  };
  return renderPanel(<Time />, methods);
};

it("gives someone who chose nothing the company's values, and their own choice after that", async () => {
  open();
  expect(await screen.findByText("22 Dec, 05:00")).toBeVisible();
  expect(useDisplay.getState()).toEqual({
    zone: "America/New_York",
    numbers: "western",
    money: null,
    market: "BSE",
  });
  act(() => usePreferences.getState().setDisplay({ time_zone: "UTC", numbers: "indian" }));
  expect(screen.getByText("22 Dec, 10:00")).toBeVisible();
  expect(useDisplay.getState()).toMatchObject({ numbers: "indian", money: "indian" });
  act(() => usePreferences.getState().setDisplay({ time_zone: null }));
  expect(screen.getByText("22 Dec, 05:00")).toBeVisible();
});

it("skips a zone that this browser doesn't know", async () => {
  usePreferences.getState().setDisplay({ time_zone: "Mars/Olympus" });
  open();
  expect(await screen.findByText("22 Dec, 05:00")).toBeVisible();
});

function Everything() {
  useDisplaySync(true);
  return <Workspace onSignedOut={() => {}} />;
}

it("changes every open panel at once from the Customize window", async () => {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: query.includes("min-width"),
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );
  usePreferences.setState({ leftTab: "screener" });
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const { user, container } = renderPanel(<Everything />, api);
  // 1,19,716.80 in a row of Positions, and ₹6,43,616 in the strip above.
  const indian = () => container.textContent.match(/\d,\d\d,\d{3}/g) ?? [];
  await screen.findByRole("table", { name: /hold/i });
  await waitFor(() => expect(indian().length).toBeGreaterThan(5));
  act(() => useDialogs.setState({ open: "customize" }));
  const dialog = await screen.findByRole("dialog", { name: "Customize" });
  const choose = async (label: string, value: string) => {
    await user.click(within(dialog).getByLabelText(label));
    // By text, because a query by role walks through some 400 zones.
    await user.click(await screen.findByText(value, { selector: "[role=option] *" }));
  };
  await choose("Numbers", "100,000 and 1.2 M");
  expect(indian()).toEqual([]);
  expect(container).toHaveTextContent(/₹\d{3},\d{3}/);

  await choose("First market", "BSE");
  expect(usePreferences.getState().display).toEqual({
    time_zone: null,
    numbers: "western",
    first_market: "BSE",
  });
  await choose("Time zone", "America/New_York");
  expect(useDisplay.getState()).toMatchObject({ zone: "America/New_York", market: "BSE" });
  await choose("Time zone", "Company: Asia/Kolkata");
  expect(useDisplay.getState().zone).toBe("Asia/Kolkata");
}, 20_000);
