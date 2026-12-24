import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AssistantTool } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { ToolsPage } from ".";

const tools: AssistantTool[] = [
  { name: "get_quote", description: "The latest price.", effect: "read", on: true },
  { name: "draft_paper_order", description: "Drafts an order.", effect: "simulate", on: true },
];

function open(methods: Partial<HarnessApi>) {
  return renderPanel(<ToolsPage />, {
    ...signedInAs("trader"),
    getAssistantTools: async () => tools,
    ...methods,
  });
}

it("says what each tool does and switches one off", async () => {
  const flip = vi.fn<HarnessApi["switchAssistantTool"]>(async (name, on) =>
    tools.map((tool) => (tool.name === name ? { ...tool, on } : tool)),
  );
  const { user } = open({ switchAssistantTool: flip });
  const price = await screen.findByRole("switch", { name: "Price" });
  expect(price).toBeChecked();
  expect(screen.getByText("The latest price.")).toBeInTheDocument();
  expect(screen.getByText("Only reads")).toBeInTheDocument();
  expect(screen.getByText("Can make changes")).toBeInTheDocument();
  await user.click(price);
  await waitFor(() => expect(price).not.toBeChecked());
  expect(flip).toHaveBeenCalledWith("get_quote", false);
});

it("says why a tool was not switched", async () => {
  const { user } = open({
    switchAssistantTool: async () => {
      throw new ApiError("forbidden", "A viewer may not change this.", 403);
    },
  });
  await user.click(await screen.findByRole("switch", { name: "Price" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("A viewer may not change this.");
});
