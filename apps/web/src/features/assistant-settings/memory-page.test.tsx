import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { type HarnessApi } from "@/api/client";
import type { ServicesData } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { MemoryPage } from ".";

it("lists what is remembered and deletes one", async () => {
  const remove = vi.fn<HarnessApi["removeAssistantFact"]>(async () => ({ facts: [], most: 50 }));
  const { user } = renderPanel(<MemoryPage />, {
    ...signedInAs("trader"),
    getAssistantMemory: async () => ({
      facts: [{ id: "one", fact: "I am patient." }],
      most: 50,
    }),
    removeAssistantFact: remove,
  });
  await user.click(await screen.findByRole("button", { name: "Delete: I am patient." }));
  await waitFor(() => expect(screen.queryByText("I am patient.")).not.toBeInTheDocument());
  expect(remove).toHaveBeenCalledWith("one");
});

it.each([
  ["gemini", false],
  ["commands", true],
] as const)("with chat mode %s, says when saved facts are used", async (mode, waits) => {
  renderPanel(<MemoryPage />, {
    ...signedInAs("trader"),
    getAssistantMemory: async () => ({ facts: [], most: 50 }),
    getServices: async (): Promise<ServicesData> => ({
      services: [],
      chat: { mode, model: mode === "gemini" ? "gemini-3.8-flash" : null },
      live_trading: false,
    }),
  });
  expect(await screen.findByText(/"remember that I only trade large companies"/)).toBeVisible();
  await waitFor(() =>
    expect(screen.queryByText(/once an AI model is connected/) !== null).toBe(waits),
  );
});

it("shows how full the memory is", async () => {
  renderPanel(<MemoryPage />, {
    ...signedInAs("trader"),
    getAssistantMemory: async () => ({
      facts: [{ id: "one", fact: "I am patient." }],
      most: 50,
    }),
  });
  const used = await screen.findByRole("progressbar", { name: "Memory used" });
  expect(used).toHaveAttribute("aria-valuenow", "1");
  expect(used).toHaveAttribute("aria-valuemax", "50");
});
