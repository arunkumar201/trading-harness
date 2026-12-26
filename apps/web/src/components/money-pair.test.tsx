import { screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ExchangeRate } from "@/api/types";
import { renderPanel } from "@/test/render";

import { MoneyPair } from "./money-pair";

const rate: ExchangeRate = {
  currency: "USD",
  rate: "84.2575",
  as_of: "2026-11-26T07:30:00Z",
  source: "sample",
  synthetic: true,
};

it("shows the original first, and tells the rate and its time on request, by keyboard", async () => {
  const { user, container } = renderPanel(
    <MoneyPair value="10000.00" currency="USD" rate={rate} />,
  );
  expect(container).toHaveTextContent("$10,000.00 ≈ ₹8,42,575");
  expect(screen.queryByText("Sample rate")).toBeNull();
  await user.tab();
  expect(screen.getByRole("button", { name: /^About ₹8,42,575\./ })).toHaveFocus();
  await user.keyboard("{Enter}");
  const about = await screen.findByRole("dialog", { name: "Exchange rate" });
  expect(about).toHaveTextContent("$1.00 is ₹84.2575");
  expect(about).toHaveTextContent("As of 26 Nov, 13:00 IST.");
  expect(screen.getByText("Sample rate")).toBeVisible();
  await user.keyboard("{Escape}");
  expect(screen.getByRole("button")).toHaveFocus();
});

it.each([
  ["without a rate", "10000.00", "USD", undefined, "$10,000.00"],
  ["for rupees", "10000.00", "INR", rate, "₹10,000.00"],
  ["for no amount", null, "USD", rate, "–"],
])("shows the original alone %s", (_, value, currency, known, text) => {
  const { container } = renderPanel(<MoneyPair value={value} currency={currency} rate={known} />);
  expect(container).toHaveTextContent(new RegExp(`^${text.replace("$", "\\$")}$`));
  expect(screen.queryByRole("button")).toBeNull();
});
