import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AssistantSettings } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { InstructionsPage } from ".";

const saved: AssistantSettings = {
  instructions: "Be brief.",
  max_steps: null,
  max_tokens: null,
  most_steps: 6,
  most_tokens: 200_000,
  model: "gemini-3.8-flash",
};

function open(methods: Partial<HarnessApi>) {
  return renderPanel(<InstructionsPage />, {
    ...signedInAs("trader"),
    getAssistantSettings: async () => saved,
    ...methods,
  });
}

it("saves the instructions and a lower step limit", async () => {
  const save = vi.fn<HarnessApi["saveAssistantSettings"]>(async (wanted) => ({
    ...saved,
    ...wanted,
  }));
  const { user } = open({ saveAssistantSettings: save });
  const box = await screen.findByLabelText("Instructions");
  expect(box).toHaveValue("Be brief.");
  await user.clear(box);
  await user.type(box, "Use tables.");
  await user.type(screen.getByLabelText("Steps in one answer"), "3");
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("Saved"));
  expect(save).toHaveBeenCalledWith({
    instructions: "Use tables.",
    max_steps: 3,
    max_tokens: null,
  });
});

it("says why nothing was saved, and keeps what was typed", async () => {
  const { user } = open({
    saveAssistantSettings: async () => {
      throw new ApiError("forbidden", "A viewer may not change this.", 403);
    },
  });
  const box = await screen.findByLabelText("Instructions");
  await user.type(box, " More.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("A viewer may not change this.");
  expect(box).toHaveValue("Be brief. More.");
});

it("says what the assistant still answers without a model", async () => {
  open({ getAssistantSettings: async () => ({ ...saved, model: null }) });
  expect(await screen.findByText(/^Model: none connected/)).toHaveTextContent(
    /simple questions and commands such as \/price/,
  );
});
