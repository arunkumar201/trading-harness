import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { FallsTable, MonthlyTable } from "./returns-tables";

const point = (date: string, net: number) => ({ date, net, gross: net, benchmark: net });
const equity = [
  point("2026-01-15", 105),
  point("2026-01-30", 110),
  point("2026-02-10", 88),
  point("2026-02-27", 99),
  point("2026-03-31", 121),
];

it("shows each month's return from the capital it started with", () => {
  render(<MonthlyTable equity={equity} capital={100} />);
  const cells = within(screen.getByRole("row", { name: /^2026/ })).getAllByRole("cell");
  expect(cells.slice(0, 5).map((cell) => cell.textContent)).toEqual([
    "2026",
    "+10.00%",
    "-10.00%",
    "+22.22%",
    "–",
  ]);
});

it("lists a fall from its high to its low, and the day it recovered", () => {
  render(<FallsTable equity={equity} capital={100} />);
  const row = screen.getByRole("row", { name: /30 Jan 2026/ });
  expect(row).toHaveTextContent("-20.00%");
  expect(row).toHaveTextContent("31 Mar 2026");
});
