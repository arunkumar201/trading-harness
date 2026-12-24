import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { NewMcpKey } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { AssistantsPage } from "./assistants-page";

const MADE: NewMcpKey = {
  id: "k1",
  name: "Laptop",
  created_at: "2026-12-23T05:00:00Z",
  expires_at: "2027-03-23T05:00:00Z",
  last_used_at: null,
  path: "/api/v1/mcp",
  key: "example-key",
};

it("shows a new key once, with an address and a configuration to copy", async () => {
  const createMcpKey = vi.fn(async () => MADE);
  const { user } = renderPanel(<AssistantsPage />, {
    ...signedInAs("trader"),
    listMcpKeys: async () => ({ path: MADE.path, keys: [] }),
    createMcpKey,
  });
  expect(await screen.findByText("You have no key yet.")).toBeVisible();
  expect(screen.getByText("It only reads and cannot trade.")).toBeVisible();
  await user.type(screen.getByLabelText("Which assistant is it for?"), " Laptop ");
  await user.click(screen.getByRole("button", { name: "Make a key" }));
  const box = within(await screen.findByRole("region", { name: "Key for Laptop" }));
  expect(createMcpKey).toHaveBeenCalledExactlyOnceWith("Laptop");

  const address = `${location.origin}/api/v1/mcp`;
  await user.click(box.getByRole("button", { name: "Copy key" }));
  expect(await navigator.clipboard.readText()).toBe("example-key");
  await user.click(box.getByRole("button", { name: "Copy address" }));
  expect(await navigator.clipboard.readText()).toBe(address);
  await user.click(box.getByRole("button", { name: "Copy configuration" }));
  expect(JSON.parse(await navigator.clipboard.readText())).toEqual({
    mcpServers: {
      "trading-harness": {
        type: "http",
        url: address,
        headers: { Authorization: "Bearer example-key" },
      },
    },
  });
  expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("example-key");
  await user.click(box.getByRole("button", { name: "Close" }));
  expect(screen.queryByText("example-key")).toBeNull();
});

it("lists the keys and removes one", async () => {
  const api = testApi();
  await api.createMcpKey("Laptop");
  await api.createMcpKey("Phone");
  const { listMcpKeys, removeMcpKey } = api;
  const { user } = renderPanel(<AssistantsPage />, {
    ...signedInAs("trader"),
    listMcpKeys,
    removeMcpKey,
  });
  await user.click(await screen.findByRole("button", { name: "Remove the key for Laptop" }));
  expect(await screen.findByText(/The key for Laptop is removed/)).toHaveFocus();
  const list = within(screen.getByRole("list", { name: "Your keys" }));
  expect(list.getAllByRole("listitem")).toHaveLength(1);
  expect(list.getByText("Phone")).toBeVisible();
});

it("asks to sign in again, and keeps the name that was typed", async () => {
  const { user } = renderPanel(<AssistantsPage />, {
    ...signedInAs("trader"),
    listMcpKeys: async () => ({ path: MADE.path, keys: [] }),
    createMcpKey: () => Promise.reject(new ApiError("fresh_login_required", "Sign in again.", 403)),
  });
  await user.type(await screen.findByLabelText("Which assistant is it for?"), "Laptop");
  await user.click(screen.getByRole("button", { name: "Make a key" }));
  expect(await screen.findByRole("form", { name: "Sign in again" })).toBeVisible();
  expect(screen.getByLabelText("Which assistant is it for?")).toHaveValue("Laptop");
});

it("lets a viewer see their keys and make none", async () => {
  renderPanel(<AssistantsPage />, {
    ...signedInAs("viewer"),
    listMcpKeys: async () => ({ path: "/api/v1/mcp", keys: [] }),
  });
  expect(await screen.findByText(/Making a key for an assistant needs/)).toBeVisible();
  expect(await screen.findByText("You have no key yet.")).toBeVisible();
  expect(screen.queryByLabelText("Which assistant is it for?")).toBeNull();
});
