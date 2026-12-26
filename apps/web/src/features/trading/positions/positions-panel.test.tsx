import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import * as format from "@/lib/format";
import { makeAccount, makeQuote, renderPanel } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { makePosition } from "../test-data";
import { PositionsPanel } from "./positions-panel";

vi.mock("@/lib/format", { spy: true });

/** jsdom has no window size. The figures of the account show here only in a narrow one. */
const windowIs = (wide: boolean) =>
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: wide,
        media: query,
        addEventListener: () => {},
        removeEventListener: () => {},
      }) as unknown as MediaQueryList,
  );

beforeEach(() => {
  windowIs(true);
  usePreferences.setState({ columns: {} });
  usePreferences.setState({ symbol: "RELIANCE" });
  useIntents.setState({ ticket: null });
});

const HELD = [
  makePosition(),
  makePosition({ symbol: "TCS", quantity: 20, average_price: "50", last_price: "50" }),
];

async function setup(positions = HELD) {
  const view = renderPanel(<PositionsPanel />, {
    getAccount: async () => makeAccount({ positions }),
  });
  await waitFor(() => expect(screen.queryByText("Loading positions")).toBeNull());
  return view;
}

const row = (symbol: string) => {
  const found = screen.getByRole("button", { name: `${symbol} NSE` }).closest("tr");
  if (!found) throw new Error(`No row for ${symbol}`);
  return within(found);
};

it("shows live value and profit, and a live total", async () => {
  const { tick } = await setup();
  tick(makeQuote("RELIANCE", 110), makeQuote("TCS", 45));
  expect(row("RELIANCE").getByText("+₹100.00")).toBeVisible();
  expect(row("RELIANCE").getByText("+10.00%")).toBeVisible();
  expect(row("TCS").getByText("-₹100.00")).toBeVisible();
  expect(screen.getByText("₹2,000")).toBeVisible();
  expect(screen.getByText("Unrealised P&L").parentElement).toHaveTextContent("₹0.00 0.00%");
});

it("redraws only the live cells of the symbol that ticked", async () => {
  const { tick } = await setup();
  tick(makeQuote("RELIANCE", 100), makeQuote("TCS", 50));
  vi.mocked(format.formatPriceIn).mockClear();
  vi.mocked(format.formatQuantity).mockClear();
  vi.mocked(format.formatMoney).mockClear();

  tick(makeQuote("RELIANCE", 101, { time: 2 }));
  // Last and value of RELIANCE. The average and the other row are not drawn again.
  expect(vi.mocked(format.formatPriceIn).mock.calls).toEqual([
    ["INR", 101],
    ["INR", 1010],
  ]);
  expect(format.formatQuantity).not.toHaveBeenCalled();
  // One for the row and one for the total.
  const signed = vi.mocked(format.formatMoney).mock.calls.filter(([, , how]) => how?.signed);
  expect(signed.map(([amount]) => amount)).toEqual([10, 10]);
});

it("opens the ticket with what can be sold", async () => {
  const { user } = await setup([makePosition({ symbol: "TCS", sellable_quantity: 6 })]);
  await user.click(screen.getByRole("button", { name: "Sell TCS" }));
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL", quantity: 6 });
  expect(usePreferences.getState().symbol).toBe("TCS");
});

it("explains why shares bought today can't be sold", async () => {
  await setup([makePosition({ sellable_quantity: 0 })]);
  const sell = screen.getByRole("button", { name: "Sell RELIANCE" });
  expect(sell).toBeDisabled();
  expect(sell).toHaveAccessibleDescription(/next session \(T\+1\).*RELIANCE 0 of 10/);
});

it("selects a symbol", async () => {
  const { user } = await setup();
  await user.click(screen.getByRole("button", { name: "TCS NSE" }));
  expect(usePreferences.getState().symbol).toBe("TCS");
  expect(screen.getByRole("button", { name: "TCS NSE" })).toHaveAttribute("aria-pressed", "true");
});

it("keeps the two listings of a company apart", async () => {
  const { user, tick } = await setup([
    makePosition(),
    makePosition({ symbol: "BSE:RELIANCE", average_price: "90" }),
  ]);
  tick(makeQuote("RELIANCE", 110), makeQuote("BSE:RELIANCE", 111));
  expect(row("RELIANCE").getByText("+₹100.00")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Sell RELIANCE BSE" }));
  expect(useIntents.getState().ticket).toMatchObject({ symbol: "BSE:RELIANCE", side: "SELL" });
  expect(screen.getByRole("button", { name: "RELIANCE BSE" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

it("compares each holding with what it cost and with the whole account", async () => {
  await setup([
    {
      ...makePosition({ quantity: 300, average_price: "100.33", last_price: "110" }),
      unrealised_pnl: "2900.00",
    },
  ]);
  expect(row("RELIANCE").getByText("30,100.00")).toBeVisible();
  // ₹33,000 of ₹10,00,000.
  expect(row("RELIANCE").getByText("3.30%")).toBeVisible();
});

it("opens performance and limits in the panel, and keeps the view in the address", async () => {
  const { user } = await setup();
  await user.click(screen.getByRole("radio", { name: "Limits" }));
  expect(await screen.findByText("The test has no getRisk.")).toBeVisible();
  expect(location.search).toContain("portfolio=limits");
  await user.click(screen.getByRole("radio", { name: "Performance" }));
  expect(await screen.findByText("The test has no getPerformance.")).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Holdings" }));
  expect(row("TCS").getByText("20")).toBeVisible();
  await waitFor(() => expect(location.search).not.toContain("portfolio"));
});

it("shows every figure of the account in a narrow window, and why one is missing", async () => {
  windowIs(false);
  await setup();
  const figures = screen.getByLabelText("Account summary");
  expect(figures).toHaveTextContent("Equity₹10,02,000");
  await waitFor(() => expect(figures).toHaveTextContent("Day P&L–The last close did not load."));
  expect(figures).toHaveTextContent("Daily loss used–The limits did not load.");
});

it("says what to do when nothing is held", async () => {
  await setup([]);
  expect(screen.getByText("You hold no shares yet")).toBeVisible();
});

it("shows an error", async () => {
  renderPanel(<PositionsPanel />);
  expect(await screen.findByRole("alert")).toHaveTextContent("The test has no getAccount.");
});

it("works out profit from the exact cost, not the rounded average price", async () => {
  // 300 shares that cost ₹30,100: the average, ₹100.33, has lost a third of a paisa.
  const position = {
    ...makePosition({ quantity: 300, average_price: "100.33", last_price: "110" }),
    unrealised_pnl: "2900.00",
  };
  const { tick } = await setup([position]);
  tick(makeQuote("RELIANCE", 110));
  expect(row("RELIANCE").getByText("+₹2,900.00")).toBeVisible();
});

const held = () =>
  screen
    .getAllByRole("button", { name: / NSE$/ })
    .filter((button) => !button.getAttribute("aria-label"))
    .map((button) => button.textContent.replace(/\s*NSE$/, ""));

it("sorts by a column, and keeps the order in the address", async () => {
  const { user } = await setup([
    makePosition({ symbol: "TCS", quantity: 1, last_price: "90" }),
    makePosition({ symbol: "ITC", quantity: 5, last_price: "130" }),
    makePosition({ symbol: "SBIN", quantity: 9, last_price: "105" }),
  ]);
  expect(held()).toEqual(["TCS", "ITC", "SBIN"]);
  await user.click(screen.getByRole("button", { name: "P&L" }));
  expect(held()).toEqual(["ITC", "SBIN", "TCS"]);
  expect(screen.getByRole("columnheader", { name: "P&L" })).toHaveAttribute(
    "aria-sort",
    "descending",
  );
  await user.click(screen.getByRole("button", { name: "Symbol" }));
  expect(held()).toEqual(["ITC", "SBIN", "TCS"]);
  await waitFor(() => expect(window.location.search).toContain("holdings_sort=-symbol"));
});

it("shows the columns that someone chose", async () => {
  const { user } = await setup();
  await user.click(screen.getByRole("button", { name: "Choose columns" }));
  await user.click(screen.getByRole("menuitemcheckbox", { name: "Invested" }));
  await user.click(screen.getByRole("menuitemcheckbox", { name: "Day %" }));
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("columnheader", { name: "Invested" })).toBeNull();
  expect(screen.getByRole("columnheader", { name: "Value" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "Day %" })).toBeInTheDocument();
  expect(usePreferences.getState().columns["holdings"]).not.toContain("invested");
});
