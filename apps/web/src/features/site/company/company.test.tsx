import { screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { renderPanel } from "@/test/render";

import { AboutPage, ContactPage, PricingPage, SecurityPage } from ".";

const show = (page: React.ReactNode) =>
  renderPanel(<>{page}</>, {
    getSession: async () => ({ required: true, authenticated: false }),
  });

it("shows no price, only placeholders, and no way to pay", () => {
  const { container } = show(<PricingPage />);
  expect(screen.getByRole("note")).toHaveTextContent("Prices are placeholders");
  expect(screen.getAllByText("Price not set")).toHaveLength(3);
  expect(container).not.toHaveTextContent(/₹|\/mo\b|per month/i);
  expect(screen.queryByRole("button", { name: /buy|subscribe|checkout/i })).toBeNull();
  const table = screen.getByRole("table", { name: "Limits of each plan" });
  expect(within(table).getByRole("row", { name: /People with an account 3 10 50/ })).toBeVisible();
});

it("marks the security page as a draft and claims no certificate", () => {
  show(<SecurityPage />);
  expect(screen.getByRole("note")).toHaveTextContent("Draft, needs review");
  expect(screen.getByText(/No certification/)).toBeVisible();
  expect(screen.getByRole("link", { name: "privacy notice" })).toHaveAttribute(
    "href",
    "/legal/privacy",
  );
});

it("says what the product is without inventing a team", () => {
  show(<AboutPage />);
  expect(screen.getByRole("heading", { level: 1, name: "About Trading harness" })).toBeVisible();
  expect(screen.getByText(/not a broker and not an adviser/)).toBeVisible();
});

it("offers public issues and marked placeholders, and no form or address", () => {
  const { container } = show(<ContactPage />);
  expect(screen.getByRole("link", { name: "Open GitHub issues" })).toHaveAttribute(
    "href",
    "https://github.com/arunkumar201/trading-harness/issues",
  );
  expect(screen.getByText("[contact address]")).toBeVisible();
  expect(container.querySelector("form, input, textarea")).toBeNull();
  expect(container).not.toHaveTextContent(/@/);
});
