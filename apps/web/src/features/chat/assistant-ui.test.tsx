import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import { Markdown } from "./markdown-view";
import { MessageQueue } from "./message-queue";
import { EMPTY_CHAT, useChatStore } from "./store";

beforeEach(() => useChatStore.setState({ ...EMPTY_CHAT, draft: "" }));

it("names the language of a code block and copies it", async () => {
  const user = userEvent.setup();
  render(<Markdown text={"```python\nprint(1)\n```"} />);
  expect(screen.getByText("python")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Copy code" }));
  expect(await navigator.clipboard.readText()).toBe("print(1)");
});

it("leaves a single tilde alone, which means about", () => {
  const { container } = render(<Markdown text="~100 to ~200" />);
  expect(container).toHaveTextContent("~100 to ~200");
});

it("lists the waiting questions and takes one back", async () => {
  const user = userEvent.setup();
  render(<MessageQueue />);
  act(() => useChatStore.setState({ queued: [{ id: "a", text: "and TCS?" }] }));
  expect(screen.getByRole("list", { name: "Waiting to be sent" })).toHaveTextContent("and TCS?");
  await user.click(screen.getByRole("button", { name: "Don't send: and TCS?" }));
  expect(useChatStore.getState().queued).toEqual([]);
});
