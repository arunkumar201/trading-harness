import { screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { AssistantSkill, AssistantSkills } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { SkillsPage } from ".";

const skill: AssistantSkill = {
  id: "one",
  name: "morning-check",
  description: "The morning summary.",
  body: "List the movers.",
};
const saved: AssistantSkills = { skills: [skill], most: 20 };

function open(methods: Partial<HarnessApi>) {
  return renderPanel(<SkillsPage />, {
    ...signedInAs("trader"),
    getAssistantSkills: async () => saved,
    ...methods,
  });
}

it("adds a skill", async () => {
  const save = vi.fn<HarnessApi["saveAssistantSkill"]>(async (_id, draft) => ({
    ...saved,
    skills: [skill, { ...draft, id: "two" }],
  }));
  const { user } = open({ saveAssistantSkill: save });
  await user.click(await screen.findByRole("button", { name: "New skill" }));
  await user.type(screen.getByLabelText("Name"), "weekly");
  await user.type(screen.getByLabelText("When to use it"), "On Fridays.");
  await user.type(screen.getByLabelText("Instructions"), "Sum up the week.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("weekly")).toBeInTheDocument();
  expect(save).toHaveBeenCalledWith(null, {
    name: "weekly",
    description: "On Fridays.",
    body: "Sum up the week.",
  });
});

it("edits a skill, and keeps what was typed when it is refused", async () => {
  const save = vi.fn<HarnessApi["saveAssistantSkill"]>(async () => {
    throw new ApiError("conflict", "You already have a skill with that name.", 409);
  });
  const { user } = open({ saveAssistantSkill: save });
  await user.click(await screen.findByRole("button", { name: "Edit morning-check" }));
  await user.type(screen.getByLabelText("Instructions"), " Briefly.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("already have a skill");
  expect(screen.getByLabelText("Instructions")).toHaveValue("List the movers. Briefly.");
  expect(save.mock.calls[0]?.[0]).toBe("one");
});

it("deletes a skill only after asking", async () => {
  const remove = vi.fn<HarnessApi["removeAssistantSkill"]>(async () => ({ ...saved, skills: [] }));
  const { user } = open({ removeAssistantSkill: remove });
  await user.click(await screen.findByRole("button", { name: "Delete morning-check" }));
  expect(remove).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Delete skill" }));
  await waitFor(() => expect(screen.queryByText("morning-check")).not.toBeInTheDocument());
  expect(remove).toHaveBeenCalledWith("one");
});

it("says when there are no skills", async () => {
  open({ getAssistantSkills: async () => ({ skills: [], most: 20 }) });
  expect(await screen.findByText("No skills yet")).toBeVisible();
});
