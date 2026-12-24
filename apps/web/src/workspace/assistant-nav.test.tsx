import { screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { renderPanel, signedInAs } from "@/test/render";

import { AssistantNav } from "./assistant-nav";

it("marks the open page, gives each an icon, and brings it into view", async () => {
  const scrollIntoView = vi.fn();
  Element.prototype.scrollIntoView = scrollIntoView;
  const { user } = renderPanel(<AssistantNav />, signedInAs("trader"));
  const memory = screen.getByRole("button", { name: "Memory" });
  for (const tab of screen.getAllByRole("button")) {
    expect(tab.querySelector("svg")).not.toBeNull();
  }
  await user.click(memory);
  expect(memory).toHaveAttribute("aria-current", "page");
  expect(scrollIntoView.mock.contexts.at(-1)).toBe(memory);
});
