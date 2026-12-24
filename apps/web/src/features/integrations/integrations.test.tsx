import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { integration as shape } from "@/api/http/integration-shapes";
import type { Integration, IntegrationState, IntegrationSummary } from "@/api/types";
import { AdminPanel } from "@/features/admin";
import { renderPanel, signedInAs, signedInAsOperator } from "@/test/render";
import { useIntents } from "@/workspace/preferences";

import { IntegrationGate, IntegrationPanels } from ".";

const SENT = {
  id: "worldmonitor",
  title: "WorldMonitor",
  summary: "World news",
  category: "news",
  licence: "AGPL-3.0, as a separate server",
  setup: "Run scripts/worldmonitor.sh",
  adds: ["World headlines", "Two chat tools"],
  enabled: false,
  state: "off",
  detail: "Turned off.",
  checked_at: null,
  revision: 2,
  settings: { cache_seconds: 60, mode: "fast", quiet: false, symbols: ["TCS", "INFY"] },
  settings_schema: {
    properties: {
      cache_seconds: { title: "Seconds to keep", type: "number", minimum: 0, maximum: 3600 },
      mode: { title: "Mode", type: "string", enum: ["fast", "full"] },
      quiet: { title: "Quiet", type: "boolean" },
      symbols: { title: "Stocks", type: "array", items: { type: "string" } },
    },
  },
  env: [
    { name: "WORLDMONITOR_URL", label: "Address", required: true, set: true },
    { name: "WORLDMONITOR_API_KEY", label: "Key", required: true, set: false },
  ],
  processes: [{ process: "worker", state: "off", detail: "Turned off.", checked_at: null }],
  updated_by: "session:asha:1a2b",
  updated_at: "2026-12-24T03:00:00Z",
};
const OFF: Integration = shape(SENT, "");
const ON: Integration = { ...OFF, enabled: true, state: "live", detail: "Connected.", revision: 3 };

beforeEach(() => window.history.replaceState(null, "", "/?admin_view=integrations"));

function setup(methods: Partial<HarnessApi> = {}) {
  return renderPanel(<AdminPanel />, {
    ...signedInAsOperator(),
    listUsers: async () => [],
    listIntegrations: async () => [OFF],
    ...methods,
  });
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const params = () => new URLSearchParams(window.location.search);

it("lists them, finds one and opens it, all in the address", async () => {
  const { user } = setup();
  await user.type(await screen.findByRole("searchbox"), "nothing");
  expect(await screen.findByText("No integration fits this search")).toBeVisible();
  await user.clear(screen.getByRole("searchbox"));
  await user.click(await screen.findByRole("button", { name: "WorldMonitor" }));
  const drawer = within(await screen.findByRole("dialog", { name: "WorldMonitor" }));
  await waitFor(() => expect(params().get("integration")).toBe("worldmonitor"));
  expect(drawer.getByText("AGPL-3.0, as a separate server")).toBeVisible();
  expect(drawer.getByText("Missing")).toBeVisible();
  expect(drawer.getByText("Set")).toBeVisible();
  expect(drawer.getByText(/Last changed by asha/)).toBeVisible();
  await user.keyboard("{Escape}");
  await waitFor(() => expect(params().get("integration")).toBeNull());
});

it("tests before it turns one on, and says so when the test fails", async () => {
  const testIntegration = vi
    .fn<HarnessApi["testIntegration"]>()
    .mockResolvedValueOnce({ ok: false, detail: "It can't be reached." })
    .mockResolvedValue({ ok: true, detail: "Connected." });
  const changeIntegration = vi.fn(async () => ON);
  const { user } = setup({ testIntegration, changeIntegration });
  await user.click(await screen.findByRole("button", { name: "WorldMonitor" }));
  await user.click(button("Test and turn on"));
  expect(await screen.findByText(/The test failed\. It can't be reached\./)).toBeVisible();
  expect(changeIntegration).not.toHaveBeenCalled();
  expect(button("Turn on anyway")).toBeVisible();

  await user.click(button("Test and turn on"));
  expect(await screen.findByText(/WorldMonitor was turned on\./)).toBeVisible();
  expect(changeIntegration).toHaveBeenCalledExactlyOnceWith("worldmonitor", {
    revision: 2,
    enabled: true,
  });
});

it("says what stops before it turns one off", async () => {
  const changeIntegration = vi.fn(async () => ({ ...OFF, revision: 4 }));
  const { user } = setup({ listIntegrations: async () => [ON], changeIntegration });
  await user.click(await screen.findByRole("button", { name: "WorldMonitor" }));
  await user.click(button("Turn off"));
  const question = within(screen.getByRole("group", { name: "Turn it off" }));
  expect(question.getByText("Two chat tools")).toBeVisible();
  expect(changeIntegration).not.toHaveBeenCalled();
  await user.click(button("Turn it off"));
  expect(changeIntegration).toHaveBeenCalledExactlyOnceWith("worldmonitor", {
    revision: 3,
    enabled: false,
  });
});

it("saves only the settings that were changed, and refuses a wrong number", async () => {
  const changeIntegration = vi
    .fn<HarnessApi["changeIntegration"]>()
    .mockRejectedValueOnce(new ApiError("conflict", "Someone else changed this.", 409))
    .mockResolvedValue({ ...OFF, revision: 3 });
  const { user } = setup({ changeIntegration });
  await user.click(await screen.findByRole("button", { name: "WorldMonitor" }));
  expect(button("Save settings")).toBeDisabled();
  const seconds = screen.getByLabelText("Seconds to keep");
  await user.clear(seconds);
  await user.type(seconds, "9999");
  expect(seconds).toHaveAccessibleDescription("Enter 3600 or less.");
  expect(button("Save settings")).toBeDisabled();
  await user.clear(seconds);
  await user.type(seconds, "90");
  await user.selectOptions(screen.getByLabelText("Mode"), "full");
  await user.click(screen.getByLabelText("Quiet"));
  const stocks = screen.getByLabelText("Stocks");
  await user.clear(stocks);
  await user.type(stocks, "TCS, ITC,");
  await user.click(button("Save settings"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this.");
  expect(seconds).toHaveValue("90");
  await user.click(button("Save settings"));
  expect(changeIntegration).toHaveBeenLastCalledWith("worldmonitor", {
    revision: 2,
    settings: { cache_seconds: 90, mode: "full", quiet: true, symbols: ["TCS", "ITC"] },
  });
  expect(await screen.findByText("Saved.")).toBeVisible();
});

const summary = (state: IntegrationState, on = false): IntegrationSummary[] => [
  { id: "worldmonitor", title: "WorldMonitor", on, state },
];
const gate = (methods: Partial<HarnessApi>) =>
  renderPanel(
    <IntegrationGate id="worldmonitor" about="It brings world news.">
      <p>The panel</p>
    </IntegrationGate>,
    methods,
  );

it("shows a panel only while its integration is on", async () => {
  const { unmount } = gate({ getIntegrations: async () => summary("degraded", true) });
  expect(await screen.findByText("The panel")).toBeVisible();
  unmount();

  gate({ ...signedInAs("viewer"), getIntegrations: async () => summary("off") });
  expect(await screen.findByText("WorldMonitor is off")).toBeVisible();
  expect(screen.getByText(/It brings world news\. Ask whoever runs this server\./)).toBeVisible();
  expect(screen.queryByRole("button")).toBeNull();
  expect(screen.queryByText("The panel")).toBeNull();
});

it("takes an operator from the gate to the switch", async () => {
  const { user } = gate({
    ...signedInAsOperator(),
    getIntegrations: async () => summary("needs_setup"),
  });
  expect(await screen.findByText("WorldMonitor needs a key or an address")).toBeVisible();
  await user.click(await screen.findByRole("button", { name: "See what is missing" }));
  await waitFor(() => expect(params().get("integration")).toBe("worldmonitor"));
  expect(params().get("admin_view")).toBe("integrations");
  expect(useIntents.getState().panel?.id).toBe("admin");
});

it("puts every panel of an integration behind its gate", async () => {
  const panels = [
    { id: "other", title: "Other", panel: () => <p>Other panel</p> },
    { id: "worldmonitor", title: "World", panel: () => <p>World panel</p> },
  ];
  const { user } = renderPanel(<IntegrationPanels panels={panels} />, {
    getIntegrations: async () => [
      ...summary("live", true),
      { id: "other", title: "Other", on: false, state: "off" },
    ],
  });
  expect(await screen.findByText("World panel")).toBeVisible(); // the one that is on
  await user.click(screen.getByRole("radio", { name: "Other (off)" }));
  expect(await screen.findByText("Other is off")).toBeVisible();
  await waitFor(() => expect(params().get("integration_panel")).toBe("other"));
});
