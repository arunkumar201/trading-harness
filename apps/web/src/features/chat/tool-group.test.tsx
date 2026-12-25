import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";

import type { ToolCallView } from "./store";
import { ToolSteps } from "./tool-steps";

const step = (n: number, state: ToolCallView["state"] = "done"): ToolCallView => ({
  call_id: `c${n}`,
  name: "get_live_quote",
  arguments: { symbol: `STOCK${n}` },
  state,
  result: null,
  error: state === "failed" ? "No price." : null,
});

it("folds many finished steps into one line that opens", async () => {
  const user = userEvent.setup();
  render(<ToolSteps content="" tools={[1, 2, 3, 4].map((n) => step(n))} />);
  expect(screen.queryByRole("list", { name: "Steps" })).toBeNull();
  await user.click(screen.getByRole("button", { name: "4 steps" }));
  expect(screen.getByRole("list", { name: "Steps" }).children).toHaveLength(4);
});

it("never folds a failed step away", () => {
  render(<ToolSteps content="" tools={[step(1), step(2), step(3), step(4, "failed")]} />);
  expect(screen.getByText("No price.")).toBeVisible();
});
