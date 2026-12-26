import { screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { makeAccount, renderPanel } from "@/test/render";
import { makeDollarAccount } from "@/test/two-markets";

import { AccountView } from "./work";

it("tells rupees and dollars apart, with the whole account in both", () => {
  renderPanel(<AccountView data={makeDollarAccount()} />);
  expect(screen.getByText("Whole account").nextSibling).toHaveTextContent(
    "₹10,00,000 + $10,000 ≈ ₹18,50,000",
  );
  expect(screen.getByRole("region", { name: "US Dollar (USD)" })).toHaveTextContent(
    /Worth now\$10,000\.00 ≈ ₹8,50,000.*Cash\$9,500\.00Charges paid\$0\.00/,
  );
  expect(screen.getByRole("row", { name: /HARBYLUX NYSE/ })).toHaveTextContent(
    /\$50\.00\$500\.00\$0\.00/,
  );
});

it("is as before with rupees alone", () => {
  const { container } = renderPanel(<AccountView data={makeAccount()} />);
  expect(container).toHaveTextContent(
    "Worth now₹10,00,000.00Since the start₹0.00Cash₹10,00,000.00Charges paid₹0.00",
  );
});
