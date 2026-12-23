import { screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { makeAccount, makeQuote, renderPanel } from "@/test/render";

import { makeOrder, makePosition } from "../test-data";
import { AccountStrip } from "./account-strip";

it("shows live equity and profit since the start, and counts held cash once", async () => {
  const account = makeAccount({
    cash: "999000",
    positions: [makePosition()],
    orders: [makeOrder()],
  });
  const { tick } = renderPanel(<AccountStrip />, { getAccount: async () => account });
  expect(await screen.findByText("₹10,00,000")).toBeInTheDocument();
  tick(makeQuote("RELIANCE", 150));
  expect(screen.getByText("₹10,00,500")).toBeInTheDocument();
  expect(screen.getByText("+₹500.00 +0.05%")).toBeInTheDocument();
  expect(screen.getByText("₹9,99,000")).toBeInTheDocument();
});

it("shows a large amount with its last digit right", async () => {
  const account = makeAccount({ cash: "100000000.01", starting_cash: "100000000.00" });
  renderPanel(<AccountStrip />, { getAccount: async () => account });
  // Equity and cash.
  expect(await screen.findAllByTitle("₹10,00,00,000.01")).toHaveLength(2);
  expect(screen.getByText(/^\+₹0\.01/)).toBeInTheDocument();
});
