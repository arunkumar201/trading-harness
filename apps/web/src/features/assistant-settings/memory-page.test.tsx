import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { type HarnessApi } from "@/api/client";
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
